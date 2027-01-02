"""
pipeline/orchestrator.py — Phase 1 pipeline business logic.
Scans Drive RAW folder → identifies persons → creates per-person reels → uploads to REVIEW.
"""

import json
import logging
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import config
from integrations.drive    import (download_video, get_new_videos, mark_as_processed,
                                    upload_draft, record_failure, flag_quality_issue)
from integrations.run_status import mark_run
from integrations import qualification as _qualification
from pipeline.stages.analyzer import analyze_session
from pipeline.stages.editor   import create_reel, compile_multi_source_reel, drain_quality_issues
from pipeline.action_validity_runtime import keep_established_rides
from pipeline.stages.identity import cluster_clips
from pipeline.stages.feedback import get_stats as _feedback_stats
from integrations.ffmpeg      import get_source_info as _get_source_info

logger = logging.getLogger(__name__)

# Durable stage timings (stage_timings.jsonl): where wall-clock time goes, per run.
from integrations.stage_timer import timed as _timed
from integrations import event_funnel as _event_funnel

_raw_create_reel = create_reel
from pipeline import render_failures as _render_failures  # noqa: E402

_raw_compile_multi_source_reel = compile_multi_source_reel


def create_reel(*args, **kwargs):  # noqa: F811 - timed wrapper over the editor entry point
    with _timed("render_reels", athlete=kwargs.get("athlete_label", "")):
        return _raw_create_reel(*args, **kwargs)


def compile_multi_source_reel(*args, **kwargs):  # noqa: F811
    # Every cluster compile (including the context-QA and re-edit paths that replace _compile_clusters) goes
    # through here, so this is where events in and reels out are recorded per athlete.
    errors_before = _render_failures.count()
    with _timed("render_reels", athlete=kwargs.get("athlete_label", "")):
        reels = _raw_compile_multi_source_reel(*args, **kwargs)
    appearances = args[0] if args else kwargs.get("appearances")
    _render_failures.record(appearances, kwargs.get("athlete_label", ""), reels, errors_before)
    _event_funnel.record_compile(kwargs.get("athlete_label", ""), appearances, reels)
    return reels

# Set to True by main() when pipeline exits with no new videos to process.
# run_tracked.py reads this flag to write no_input instead of succeeded.
no_input: bool = False
# Set when every source was analysed and none of them shows a ride: a result, not a failure.
no_rides: bool = False
# The first error that stopped the analysis of a source; run_tracked.py shows it when the run leaves no draft.
analysis_error: str = ""

_LARGE_FILE_BYTES    = 100_000_000
_MAX_DL_WORKERS      = min(4, config.MAX_CUT_WORKERS)
_MAX_UL_WORKERS      = 3
_ANALYSIS_WORKERS    = max(1, int(os.getenv("ANALYSIS_WORKERS", "3")))
_MAX_STAGED_ATTEMPTS = 5
_MIN_FREE_GB         = 5.0

_FILENAME_SPORT_HINTS: dict[str, str] = {
    "surf":     "surfing",
    "swim":     "swimming",
    "skate":    "skateboarding",
    "ski":      "skiing",
    "snow":     "snowboarding",
    "football": "football",
    "soccer":   "soccer",
    "basket":   "basketball",
    "cycl":     "cycling",
    "moto":     "motocross",
    "parkour":  "parkour",
}


def _print_qa_result(reel: str, qa: dict) -> None:
    verdict = qa.get("verdict", "PASS")
    score   = qa.get("engagement_score", "?")
    if qa.get("deliverable_score") is not None:
        score = f"{score} deliverable={qa.get('deliverable_score')}"
    overall = qa.get("overall", "")
    name    = Path(reel).name
    if verdict == "FAIL":
        tech_issues = qa.get("technical", {}).get("issues", [])
        weak = {k: v for k, v in qa.get("content", {}).items()
                if isinstance(v, (int, float)) and v < 6}
        detail = []
        if tech_issues:
            detail.append(f"technical: {tech_issues}")
        if weak:
            detail.append(f"weak: {weak}")
        print(f"  ⚠️  Reel QA FAIL [{name}] engagement={score} — "
              f"{'; '.join(detail) or overall}")
    else:
        print(f"  ✅ Reel QA PASS [{name}] engagement={score} — {overall}")
    # Defects are printed for PASS too — minor issues are still worth a look.
    for d in qa.get("defects", []):
        sev  = str(d.get("severity", "minor")).upper()
        mark = "🔴" if sev == "CRITICAL" else "🟡"
        at   = d.get("at_seconds")
        at_s = f" @{at:.0f}s" if isinstance(at, (int, float)) else ""
        print(f"     {mark} {d.get('type', '?')}{at_s} — {d.get('note', '')}")


def _qa_blocking(qa: dict) -> bool:
    """A reel blocks on QA only for critical content defects — the class of
    problem the re-edit loop can actually fix by dropping/adjusting clips."""
    if qa.get("verdict") != "FAIL":
        return False
    return any(str(d.get("severity", "")).lower() == "critical"
               for d in qa.get("defects", []))


# Defect types fixed by REMOVING the offending clip from the timeline.
_DROP_DEFECTS = {"DUPLICATE_MOMENT", "IDENTITY_MISMATCH", "SOFT_FOCUS",
                 "NO_VISIBLE_ACTION", "DEAD_TIME", "LOW_QUALITY"}


from pipeline.rendered_timeline import (
    event_index_for_qa_defect as _event_index_for_qa_defect,
)


def _reedit_is_noop(before: list[dict], after: list[dict]) -> tuple[bool, str]:
    """True when re-rendering `after` would reproduce `before` (see pipeline.qa_reedit_noop)."""
    from pipeline import qa_reedit_noop
    if not qa_reedit_noop.enabled():
        return False, ""
    from integrations.ffmpeg import get_duration
    return qa_reedit_noop.reedit_is_noop(before, after, get_duration)


def _apply_qa_fixes(ordered_events: list[dict], defects: list[dict]) -> tuple[list[dict], bool]:
    """Translate QA defects into event-level edits.

    ordered_events is the reel timeline (including the cold-open teaser, which
    carries "_teaser": True). Defect timestamps are mapped to clips via estimated
    clip durations. Returns (fixed_events_without_teaser, changed) — the teaser
    is stripped because recompilation rebuilds it from the new climax.
    """
    # Rendered event offsets are persisted by the editor. Legacy metadata falls
    # back to source duration, but event IDs always take precedence.
    drop: set[int] = set()
    fixed = [dict(ev) for ev in ordered_events]
    changed = False
    n_real = sum(1 for ev in ordered_events if not ev.get("_teaser"))

    for d in defects:
        if str(d.get("severity", "")).lower() != "critical":
            continue
        dtype = str(d.get("type", "")).upper()
        at    = d.get("at_seconds")
        idx   = _event_index_for_qa_defect(fixed, d)

        if dtype == "BAD_FIRST_CLIP":
            idx = next((i for i, ev in enumerate(fixed) if not ev.get("_teaser")), None)
            if idx is not None and n_real - len(drop) > 1:
                drop.add(idx); changed = True
            continue
        if idx is None or fixed[idx].get("_teaser"):
            continue  # unmappable, or points at the intentional cold-open
        if dtype in _DROP_DEFECTS:
            if n_real - len(drop) > 1:   # never drop the last real clip
                drop.add(idx); changed = True
        elif dtype == "UNNATURAL_SLOWMO":
            edit = dict(fixed[idx].get("edit") or {})
            if edit.get("slowmo"):
                edit["slowmo"] = False
                fixed[idx]["edit"] = edit
                changed = True
        elif dtype == "PREMATURE_CUT":
            fixed[idx]["end"] = float(fixed[idx]["end"]) + 3.0  # clamped at cut time
            changed = True

    if not changed:
        return ordered_events, False
    result = [ev for i, ev in enumerate(fixed)
              if i not in drop and not ev.get("_teaser")]
    return result, bool(result)


def _qa_gate(reels: list[str], events_out: list, sport: str, athlete_label: str,
             recompile, **kwargs) -> tuple[list[str], dict, set[str]]:
    """QA every clean reel; critical FAILs trigger automatic re-edit + re-check.

    recompile(events, new_events_out) → list[str] rebuilds a reel (and its music
    sibling) from an adjusted event list. After config.QA_MAX_RETRIES the reel is
    kept but flagged so the draft name tells the operator it needs manual review.

    Returns (final_reels, events_by_reel, flagged_paths).
    """
    events_by_reel: dict = {p: evs for p, evs in events_out}
    flagged: set[str] = set()
    if not config.QA_REEL_CHECK or not reels:
        return reels, events_by_reel, flagged

    from pipeline import reel_backup
    from pipeline.stages.analyzer import qa_check_reel
    final = list(reels)

    for reel in [r for r in reels if "_music" not in os.path.basename(r)]:
        _write_status("qa", 0.46, reel=Path(reel).name[:60],
                      athlete=str(athlete_label)[:60])
        qa = qa_check_reel(reel, sport=sport, athlete_label=athlete_label, events=events_by_reel.get(reel))
        _print_qa_result(reel, qa)
        cur, attempt, skipped_noop = reel, 0, 0

        while config.QA_GATE and _qa_blocking(qa) and attempt < config.QA_MAX_RETRIES:
            evs = events_by_reel.get(cur)
            if not evs:
                break
            fixed, ok = _apply_qa_fixes(evs, qa.get("defects", []))
            if not ok:
                print("  ⏭️  No actionable fix for QA defects — keeping reel as-is")
                break
            noop, why = _reedit_is_noop(evs, fixed)
            if noop:
                # The editor would clamp the repair away (e.g. a PREMATURE_CUT extension on a clip that
                # already runs to the end of its source): the render would come out identical.
                print(f"  ⏭️  QA re-edit would not change the render ({why}) — "
                      f"skipping the re-render and re-check")
                skipped_noop += 1
                break
            attempt += 1
            n_before = sum(1 for e in evs if not e.get("_teaser"))
            print(f"  🔁 QA re-edit {attempt}/{config.QA_MAX_RETRIES}: "
                  f"{n_before}→{len(fixed)} clip(s)")
            _write_status("qa", 0.47, reel=Path(cur).name[:60],
                          re_edit=f"{attempt}/{config.QA_MAX_RETRIES}")
            new_out: list = []
            previous = reel_backup.set_aside([cur, cur.replace(".mp4", "_music.mp4")])
            try:
                new_reels = recompile(fixed, new_out)
            except Exception:
                logger.exception("QA re-edit recompile failed — keeping previous reel")
                reel_backup.restore(previous)
                break
            new_clean = next((r for r in new_reels or []
                              if "_music" not in os.path.basename(r)), None)
            if not new_clean:
                reel_backup.restore(previous)
                break
            for p, e in new_out:
                events_by_reel[p] = e
            from pipeline.qa_gate_policy import qa_gate_score as _score_of
            new_evs = events_by_reel.get(new_clean) or fixed
            new_qa = qa_check_reel(new_clean, sport=sport, athlete_label=athlete_label, events=new_evs)
            _print_qa_result(new_clean, new_qa)

            # PQ-37: Never accept a re-edit that drops a previously verified action without an explicit
            # critical drop defect, or that stays blocking while worsening critical defect count / gate score.
            had_drop_defect = any(
                str(d.get("severity", "")).lower() == "critical"
                and str(d.get("type", "")).upper() in _DROP_DEFECTS
                for d in (qa.get("defects") or [])
                if isinstance(d, dict)
            )
            prev_verified = {
                str(e.get("ride_uid") or e.get("event_uid") or e.get("event_id") or "")
                for e in evs
                if isinstance(e, dict)
                and not e.get("_teaser")
                and str(e.get("ride_uid") or e.get("event_uid") or e.get("event_id") or "")
                and (e.get("complete_action_window_preserved") or (e.get("action_validity") or {}).get("verdict") == "VALID")
            }
            next_verified = {
                str(e.get("ride_uid") or e.get("event_uid") or e.get("event_id") or "")
                for e in new_evs
                if isinstance(e, dict) and not e.get("_teaser")
            }
            prev_crit = sum(1 for d in (qa.get("defects") or []) if isinstance(d, dict) and str(d.get("severity", "")).lower() == "critical")
            new_crit = sum(1 for d in (new_qa.get("defects") or []) if isinstance(d, dict) and str(d.get("severity", "")).lower() == "critical")
            dropped_verified = bool(prev_verified - next_verified) and not had_drop_defect
            regressed_while_blocking = _qa_blocking(new_qa) and (new_crit > prev_crit or (_score_of(new_qa) < _score_of(qa) and new_crit >= prev_crit))
            if dropped_verified or regressed_while_blocking:
                reason = "dropped_verified_action" if dropped_verified else "qa_regression"
                print(f"  ↩️  Rolling back QA re-edit ({reason}) — keeping prior verified reel")
                for p, _ in new_out:
                    if p != cur:
                        events_by_reel.pop(p, None)
                for nr in new_reels:
                    if nr not in (cur, cur.replace(".mp4", "_music.mp4")) and os.path.exists(nr):
                        try:
                            os.remove(nr)
                        except OSError:
                            pass
                reel_backup.restore(previous)
                events_by_reel[cur] = evs
                qa["reedit_rolled_back"] = True
                qa["reedit_rollback_reason"] = reason
                _record_kept_reel_qa(cur, qa)
                break
            reel_backup.discard(previous)

            # Swap old reel + its music sibling for the verified re-edited versions
            sibling = cur.replace(".mp4", "_music.mp4")
            for old in (cur, sibling):
                if old in final:
                    final.remove(old)
                if old not in new_reels and os.path.exists(old):
                    try: os.remove(old)
                    except OSError: pass
            final.extend(r for r in new_reels if r not in final)
            cur = new_clean
            qa = new_qa

        if _qa_blocking(qa):
            flagged.add(cur)
            skipped = f", {skipped_noop} no-op re-edit(s) skipped" if skipped_noop else ""
            print(f"  🚩 QA still failing after {attempt} re-edit(s){skipped} — "
                  f"uploading FLAGGED for operator review")

    return final, events_by_reel, flagged


def _record_kept_reel_qa(reel: str, qa: dict) -> None:
    """The rejected re-edit was judged under the same file name; the verdict on record must be the kept reel's."""
    from pipeline.publishable_pending_scope import current_scope_token
    from pipeline.publishable_qa_evidence import record_qa_result

    token = current_scope_token()
    if token:
        record_qa_result(reel, qa, invocation_token=token)


_raw_qa_gate = _qa_gate


def _qa_gate(reels, events_out, sport, athlete_label, recompile, **kwargs):  # noqa: F811
    with _timed("qa_gate", athlete=athlete_label):
        return _raw_qa_gate(reels, events_out, sport, athlete_label, recompile, **kwargs)


def _group_appearances(events: list[dict]) -> list[dict]:
    """Group _src-tagged events back into the appearances structure the
    multi-source compiler expects, preserving source order."""
    by_src: dict[str, list[dict]] = {}
    order: list[str] = []
    for ev in events:
        src = ev.get("_src")
        if not src:
            continue
        if src not in by_src:
            by_src[src] = []
            order.append(src)
        by_src[src].append({k: v for k, v in ev.items() if k != "_src"})
    return [{"path": src, "events": by_src[src]} for src in order]


def _drain_and_flag(filename_to_file_id: dict[str, str]) -> None:
    from pipeline.stages.editor import drain_quality_issues
    issues = drain_quality_issues()
    if not issues:
        return
    by_video: dict[str, set[str]] = {}
    for issue in issues:
        by_video.setdefault(issue["video"], set()).add(issue["reason"])
    for video_name, reasons in by_video.items():
        file_id = filename_to_file_id.get(video_name)
        reason_str = ", ".join(sorted(reasons))
        if file_id:
            flag_quality_issue(file_id, reason_str)
        print(f"  ⚠️  Quality issues for '{video_name}': {reason_str}")


def _check_disk_space() -> None:
    os.makedirs(config.TMP_DIR, exist_ok=True)  # fresh CI runners start without it
    free = shutil.disk_usage(config.TMP_DIR).free / (1024 ** 3)
    if free < _MIN_FREE_GB:
        raise RuntimeError(
            f"Insufficient disk space: {free:.1f} GB free in {config.TMP_DIR} "
            f"(need ≥{_MIN_FREE_GB} GB)"
        )


def _retry_pending_uploads() -> None:
    pending_dir = config.PENDING_UPLOADS_DIR
    if not os.path.isdir(pending_dir):
        return
    staged = [f for f in os.listdir(pending_dir) if f.endswith(".mp4")]
    if not staged:
        return
    print(f"\n📂 Retrying {len(staged)} staged reel(s) from previous run...")
    for filename in staged:
        reel_path   = os.path.join(pending_dir, filename)
        name_path   = reel_path + ".name"
        count_path  = reel_path + ".attempts"
        ledger_path = reel_path + ".ledger.json"
        try:
            attempts = int(open(count_path).read())
        except Exception:
            attempts = 0
        if attempts >= _MAX_STAGED_ATTEMPTS:
            logger.error("Staged reel '%s' failed %d time(s) — removing", filename, attempts)
            print(f"  ❌ Abandoned '{filename}' after {attempts} retries — deleted")
            for p in (reel_path, name_path, count_path, ledger_path):
                try: os.remove(p)
                except OSError: pass
            continue
        draft_name = open(name_path, encoding="utf-8").read().strip() if os.path.exists(name_path) else filename
        try:
            if os.path.exists(ledger_path):
                import json as _json
                from pipeline import draft_ledger
                ctx = _json.loads(open(ledger_path, encoding="utf-8").read())
                store = draft_ledger.default_store(upload_draft)
                if store is not None and isinstance(ctx, dict) and ctx.get("cid"):
                    draft_ledger.publish(
                        store,
                        cid=ctx["cid"],
                        draft_name=draft_name,
                        plan=ctx.get("plan", ""),
                        render_path=reel_path,
                        run_id=ctx.get("run_id", ""),
                        qa_verdict=ctx.get("qa_verdict", "PASS"),
                        members=ctx.get("members", []),
                    )
                else:
                    upload_draft(reel_path, draft_name)
            else:
                upload_draft(reel_path, draft_name)
            for p in (reel_path, name_path, count_path, ledger_path):
                try: os.remove(p)
                except OSError: pass
            print(f"  ✅ Staged reel uploaded: {draft_name}")
        except Exception as exc:
            with open(count_path, "w") as f:
                f.write(str(attempts + 1))
            logger.warning("Staged reel still failing (%d/%d): %s — %s",
                           attempts + 1, _MAX_STAGED_ATTEMPTS, draft_name, exc)
            print(f"  ❌ Still failing ({attempts + 1}/{_MAX_STAGED_ATTEMPTS}): {draft_name}")


def _save_reel_metadata(draft_name: str, sport: str,
                        events: list[dict], source_quality: dict) -> None:
    try:
        meta_file = config.REEL_METADATA_FILE
        try:
            with open(meta_file) as f:
                metadata: dict = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            metadata = {}
        metadata[draft_name] = {
            "sport":          sport,
            "events":         [
                {
                    "type":        e.get("type", ""),
                    "score":       e.get("score", "?"),
                    "start":       e.get("start"),
                    "end":         e.get("end"),
                    "description": e.get("description", ""),
                    "edit":        e.get("edit", {}),
                }
                for e in events
            ],
            "source_quality": source_quality,
        }
        tmp = meta_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False)
        os.replace(tmp, meta_file)
    except Exception as e:
        logger.warning("Failed to save reel metadata for %s: %s", draft_name, e)


from pipeline.draft_identity_metadata import athlete_key_of  # noqa: E402,F401  (re-exported)


def _record_draft_sources(draft_name: str, sources: list[dict],
                          sport: str, athlete_desc: str, athlete_key: str | None = None) -> None:
    """Persist draft → raw-source mapping in the database (CI runners are ephemeral;
    this is what makes operator 'reprocess this reel' possible later)."""
    try:
        from integrations.reel_store import record_draft
        record_draft(draft_name, sources, sport, athlete_desc, athlete_key)
    except Exception as e:
        logger.debug("Draft source recording skipped (non-critical): %s", e)


# Requests this run re-queued, so the run closes exactly these and each by its own result.
_QUEUED_REPROCESS: list[dict] = []


def _request_defect_types(req: dict) -> list[str]:
    """The defect codes the request was opened for (qa_defects, else the code before ':' in its reasons)."""
    codes: set[str] = set()
    for defect in req.get("qa_defects") or []:
        if isinstance(defect, dict) and defect.get("type"):
            codes.add(str(defect["type"]).upper())
    if not codes:
        for reason in req.get("approval_blocked_reasons") or []:
            head = str(reason).split(":", 1)[0].strip().upper()
            if head and head.replace("_", "").isalnum():
                codes.add(head)
    return sorted(codes)


def _part_defect_types(part: dict) -> set[str]:
    from pipeline.reprocess_binding import part_defect_types
    return part_defect_types(part)


def reprocess_verdicts(queued: list[dict], manifest: dict) -> dict[str, dict]:
    """For each re-queued request: its repair verdict (pipeline.reprocess_binding.judge).

    A request bound to an athlete and an output (`target_athlete_key`, `original_output_sha256`) is `done` only
    when that athlete, found in this run by overlap with the original actions, has a publishable reel without the
    request's defect types and with a different content hash. A request without a binding keeps the conservative
    rule: every reel from its sources publishable and none still carrying a requested defect type.
    """
    from pipeline.reprocess_binding import judge
    return {str(req["id"]): judge(req, manifest) for req in queued or [] if req.get("id")}


def reprocess_outcomes(queued: list[dict], manifest: dict) -> dict[str, bool]:
    """`reprocess_verdicts` reduced to verified / not verified."""
    return {req_id: verdict["verified"] is True for req_id, verdict in reprocess_verdicts(queued, manifest).items()}


def _handle_reprocess_requests() -> list[str]:
    """Consume operator reprocess requests from the database.

    For each pending request: re-queue the raw source video(s) (PROCESSED → RAW
    in Drive) and inject the operator's notes into this run's analysis prompts.
    Returns the operator-note keys created, so main() can clear them after the
    run (they are reprocess-specific and must not leak into future sessions).
    """
    from integrations import qualification
    if qualification.active():
        # Operator reprocess requests belong to production: a qualification run never reads, claims or acts on them.
        qualification.record("reprocess_stage_skipped")
        return []
    import config as _config
    from pipeline import inference_memory_policy as _memory
    if _memory.using_inference_key(getattr(_config, "DB_INFERENCE_KEY", "")):
        # The least-privilege inference role cannot read reprocess_requests (it carries operator notes about these
        # videos); requests are resolved by a separate pre-step with the service key, never inside inference.
        _memory.record("reprocess_requests", "stage_skipped_inference_role")
        return []
    try:
        from integrations.reel_store import (claim_reprocess,
                                                    fetch_pending_reprocess,
                                                    lookup_draft_sources,
                                                    mark_reprocess,
                                                    recover_stale_reprocess)
        # Requests a crashed or finished run left `queued` go back to `pending` (bounded by max_attempts) or to
        # `failed_max_attempts`, before this run looks for work.
        for req_id, state in recover_stale_reprocess(os.getenv("PIPELINE_RUN_ID") or None).items():
            print(f"  🔁 stale reprocess request {str(req_id)[:8]}: {state}")
        requests = fetch_pending_reprocess()
    except Exception as e:
        logger.debug("Reprocess check skipped: %s", e)
        return []
    if not requests:
        return []

    from integrations.drive import requeue_video
    from pipeline.stages.feedback import record_operator_note
    print(f"\n🔁 {len(requests)} operator reprocess request(s) found")
    note_keys: list[str] = []
    for req in requests:
        req_id     = req.get("id", "")
        draft_name = req.get("draft_name", "") or ""
        notes      = (req.get("notes") or "").strip()
        # Claim before any work: a request another worker already claimed is skipped, not processed twice.
        if not claim_reprocess(req_id, os.getenv("PIPELINE_RUN_ID") or None):
            print(f"  ↪️  reprocess request {req_id[:8]} already claimed elsewhere — skipped")
            continue
        sources    = lookup_draft_sources(draft_name) if draft_name else []
        requeued   = 0
        for src in sources:
            if src.get("id") and requeue_video(src["id"]):
                requeued += 1
        if requeued:
            print(f"  ↩️  '{draft_name}': {requeued} source video(s) re-queued")
            if notes:
                key = f"reprocess_{req_id[:8]}"
                record_operator_note(key, notes)
                note_keys.append(key)
            _QUEUED_REPROCESS.append({
                "id": req_id, "draft_name": draft_name,
                "sources": sorted({str(src.get("name") or "") for src in sources if src.get("name")}),
                "defect_types": _request_defect_types(req),
                "target_athlete_key": req.get("target_athlete_key"),
                "original_output_sha256": req.get("original_output_sha256"),
            })
        else:
            print(f"  ⚠️  '{draft_name}': source videos not found — cannot reprocess")
            mark_reprocess(req_id, "source_not_found")
    return note_keys


def _safe_draft_name(description: str) -> str:
    safe  = "".join(c if c.isalnum() or c in " _-" else "_" for c in description)
    safe  = safe.strip()[:50].strip()
    today = date.today().strftime("%Y%m%d")
    return f"DRAFT_{safe}_{today}.mp4"


def _dominant_activity(clip_analyses: list[dict]) -> str:
    from collections import Counter
    counts: Counter = Counter()
    for ca in clip_analyses:
        act = ca.get("analysis", {}).get("activity", "")
        if act and act not in ("unknown", "other", "sport", ""):
            counts[act] += 1
    if counts:
        return counts.most_common(1)[0][0]
    for ca in clip_analyses:
        name = ca.get("meta", {}).get("name", "").lower()
        for kw, sport in _FILENAME_SPORT_HINTS.items():
            if kw in name:
                return sport
    return "sport"


def _remember_activity(clip_analyses: list[dict]) -> list[dict]:
    """Keep each recording's own sport on its events: one upload may hold several (context_qa_gate.events_activity reads it)."""
    for ca in clip_analyses:
        analysis = ca.get("analysis") or {}
        act = analysis.get("activity")
        if act and act not in ("unknown", "other", "sport"):
            for person in analysis.get("persons") or []:
                for event in person.get("events") or []:
                    event["source_activity"] = act
    return clip_analyses


def _classify_input(videos: list[dict]) -> str:
    def _size(v: dict) -> int:
        try:
            return int(v.get("size", "0"))
        except (ValueError, TypeError):
            return 0
    # One large video is a session like any other. It used to go through _process_long_video, which does not match or verify
    # athletes and which no qualification run covered: the same ride got another treatment when it was uploaded alone.
    if any(_size(v) > _LARGE_FILE_BYTES for v in videos):
        return "mixed_session"
    return "clips_session"


def _write_status(stage: str, progress: float, **meta) -> None:
    """Best-effort pipeline status update (visible live in the operator app)."""
    try:
        from integrations.reel_store import write_pipeline_status
        write_pipeline_status(stage, progress, **meta)
    except Exception:
        pass


def _compile_clusters(clusters: list[dict], activity: str,
                      fn_to_id: dict[str, str] | None = None) -> int:
    """SHADOWED IN PRODUCTION (PA-14): pipeline.context_qa_gate.install replaces this function with
    compile_clusters_with_context_qa at startup, and real_identity_gate wraps that. A change made only here is inert in
    a real run (Gate A run 44140263067: fault hooks placed here never fired). Change the context-QA path."""
    if os.getenv("SPORTREEL_ALLOW_SHADOWED_COMPILE_CLUSTERS", "").strip() != "1":
        raise RuntimeError(
            "PA-14: orchestrator._compile_clusters is shadowed in production; install pipeline.bootstrap / context_qa_gate first."
        )
    pending: list[tuple[str, str]] = []
    pending_meta: list[tuple[str, str, list[dict], dict]] = []
    fn_to_id = fn_to_id or {}
    for ci, cluster in enumerate(clusters):
        _write_status("editing", 0.30 + 0.15 * (ci / max(1, len(clusters))),
                      cluster=f"{ci + 1}/{len(clusters)}",
                      athlete=str(cluster.get("description", ""))[:60])
        first_path     = cluster["appearances"][0]["path"] if cluster["appearances"] else None
        source_quality = _get_source_info(first_path) if first_path else {}
        all_events     = [ev for app in cluster["appearances"] for ev in app.get("events", [])]
        events_out: list[tuple[str, list[dict]]] = []
        reels = compile_multi_source_reel(cluster["appearances"], sport=activity,
                                          athlete_label=cluster["description"],
                                          _events_out=events_out)

        def _recompile(evs: list[dict], out: list) -> list[str]:
            return compile_multi_source_reel(_group_appearances(evs), sport=activity,
                                             athlete_label=cluster["description"],
                                             _events_out=out)

        _qualification.fault("before_qa")
        reels, events_by_reel, flagged = _qa_gate(
            reels, events_out, activity, cluster["description"], _recompile)

        sources = [{"id": fn_to_id.get(Path(app["path"]).name, ""),
                    "name": Path(app["path"]).name}
                   for app in cluster["appearances"]]
        clean_count = sum(1 for r in reels if "_music" not in os.path.basename(r))
        clean_idx   = 0
        for reel in reels:
            is_music = "_music" in os.path.basename(reel)
            if not is_music:
                clean_idx += 1
            part_label  = f" (part {clean_idx})" if clean_count > 1 else ""
            music_label = " (music)" if is_music else ""
            qa_label    = " QA-FLAGGED" if reel in flagged else ""
            name        = _safe_draft_name(cluster["description"] + part_label
                                           + music_label + qa_label)
            reel_events = events_by_reel.get(reel, all_events)
            pending.append((reel, name))
            pending_meta.append((reel, name, reel_events, source_quality))
            _record_draft_sources(name, sources, activity, cluster["description"], athlete_key_of(reel_events))

    def _upload_one(args: tuple[str, str]) -> bool:
        reel_path, name = args
        try:
            upload_draft(reel_path, name)
            _qualification.fault("after_first_upload")
            return True
        except Exception as exc:
            os.makedirs(config.PENDING_UPLOADS_DIR, exist_ok=True)
            staged = os.path.join(config.PENDING_UPLOADS_DIR, os.path.basename(reel_path))
            try:
                shutil.move(reel_path, staged)
                with open(staged + ".name", "w") as f:
                    f.write(name)
                logger.error("Upload failed for '%s' — staged at %s for next run", name, staged)
                print(f"⚠️  Upload failed — reel saved to pending_uploads/ for next run")
            except Exception:
                logger.error("Could not stage reel %s — reel lost: %s", reel_path, exc)
            return False
        finally:
            try:
                if os.path.exists(reel_path):
                    os.remove(reel_path)
            except OSError:
                pass

    if not pending:
        return 0
    workers = min(len(pending), _MAX_UL_WORKERS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_upload_one, pending))

    total = len(pending)
    for idx, ((reel_path, name), ok, (_, _, events, src_q)) in enumerate(
        zip(pending, results, pending_meta), start=1
    ):
        if ok:
            _save_reel_metadata(name, activity, events, src_q)
            try:
                from integrations.reel_store import write_pipeline_status
                write_pipeline_status(
                    "uploading",
                    0.50 + 0.40 * (idx / total),
                    uploaded=idx,
                    total=total,
                    reel_name=name,
                )
            except Exception:
                pass

    return sum(results)


def _safe_size(video: dict) -> int:
    try:
        return int(video.get("size", "0"))
    except (ValueError, TypeError):
        return 0


def _download_one(video_meta: dict) -> dict | None:
    try:
        path = download_video(video_meta["id"], video_meta["name"])
        return {"path": path, "meta": video_meta}
    except Exception:
        logger.exception("Download failed for %s", video_meta["name"])
        if record_failure(video_meta["id"]):
            mark_as_processed(video_meta["id"])
        return None


def _process_long_video(video_meta: dict) -> int:
    file_id  = video_meta["id"]
    filename = video_meta["name"]
    print(f"\n{'='*60}")
    print(f"🎬 Long video: {filename}")
    print(f"{'='*60}")
    try:
        local_path = download_video(file_id, filename)
    except Exception:
        logger.exception("Skipping %s — download failed", filename)
        if record_failure(file_id):
            mark_as_processed(file_id)
        return 0
    try:
        session = analyze_session(local_path)
    except Exception as exc:
        _note_analysis_error(exc)
        logger.exception("Analysis failed for %s — will retry (up to 3 times)", filename)
        if record_failure(file_id):
            mark_as_processed(file_id)
        try: os.remove(local_path)
        except OSError: pass
        return 0
    activity = session.get("activity", "sport")
    persons  = session.get("persons", [])
    if not persons:
        print(f"⚠️ No persons detected in '{filename}' — skipping")
        mark_as_processed(file_id)
        try: os.remove(local_path)
        except OSError: pass
        return 0
    print(f"👥 Detected {len(persons)} person(s): "
          f"{', '.join(p['description'][:30] for p in persons)}")
    source_quality = _get_source_info(local_path)
    _fn_to_id = {filename: file_id}
    drafts = 0
    for person in persons:
        if not person.get("events"):
            continue
        events_out: list[tuple[str, list[dict]]] = []
        reels = create_reel(local_path, person["events"], sport=activity,
                            athlete_label=person["description"],
                            _events_out=events_out)

        def _recompile(evs: list[dict], out: list) -> list[str]:
            cleaned = [{k: v for k, v in ev.items() if k != "_src"} for ev in evs]
            return create_reel(local_path, cleaned, sport=activity,
                               athlete_label=person["description"], _events_out=out)

        reels, events_by_reel, flagged = _qa_gate(
            reels, events_out, activity, person["description"], _recompile)
        _drain_and_flag(_fn_to_id)
        clean_count = sum(1 for r in reels if "_music" not in os.path.basename(r))
        clean_idx   = 0
        for reel in reels:
            is_music = "_music" in os.path.basename(reel)
            if not is_music:
                clean_idx += 1
            part_label  = f" (part {clean_idx})" if clean_count > 1 else ""
            music_label = " (music)" if is_music else ""
            qa_label    = " QA-FLAGGED" if reel in flagged else ""
            name        = _safe_draft_name(person["description"] + part_label
                                           + music_label + qa_label)
            reel_events = events_by_reel.get(reel, person["events"])
            try:
                upload_draft(reel, name)
                _save_reel_metadata(name, activity, reel_events, source_quality)
                _record_draft_sources(name, [{"id": file_id, "name": filename}],
                                      activity, person["description"], athlete_key_of(reel_events))
                drafts += 1
            except Exception:
                logger.exception("Draft upload failed for %s", name)
            finally:
                try: os.remove(reel)
                except OSError: pass
    mark_as_processed(file_id)
    try: os.remove(local_path)
    except OSError: pass
    return drafts



def _analyze_one_source(item: dict) -> dict | None:
    """Analyze one downloaded source; on failure record it and drop the file (never raises)."""
    from integrations.stage_timer import timed
    try:
        with timed("analyze_source", source=item["meta"]["name"]):
            analysis = analyze_session(item["path"])
    except Exception as exc:
        _note_analysis_error(exc)
        logger.exception("Analysis failed for %s — will retry", item["meta"]["name"])
        if record_failure(item["meta"]["id"]):
            mark_as_processed(item["meta"]["id"])
        try: os.remove(item["path"])
        except OSError: pass
        return None
    return {"path": item["path"], "analysis": analysis, "meta": item["meta"]}


def _note_analysis_error(exc: Exception) -> None:
    global analysis_error
    analysis_error = globals().get("analysis_error") or f"{type(exc).__name__}: {exc}"[:300]


def _analysis_progress_update(
    *, completed: int, total: int, failed: int, elapsed_seconds: float
) -> None:
    """Persist each source completion so a slow YOLO/Gemini stage is observable."""
    try:
        from integrations.reel_store import write_pipeline_status
        progress = 0.20 + 0.09 * completed / max(1, total)
        write_pipeline_status(
            "analyzing", progress,
            source_completed=completed, source_total=total,
            source_failed=failed, analysis_elapsed_seconds=round(elapsed_seconds, 1),
        )
    except Exception as exc:
        # Telemetry is observational; tests may stub logger and the database may be
        # temporarily unavailable. Never fail media processing on this path.
        warning = getattr(logger, "warning", None)
        if callable(warning):
            warning("Nonblocking analysis progress update failed: %s", exc)


def _analyze_downloaded(downloaded: list[dict]) -> list[dict]:
    """Run per-source analysis with bounded parallelism and visible progress.

    Unlike list(pool.map(...)), as_completed reports finished sources immediately
    even when the first source takes much longer. Final results remain in original
    source order for stable athlete/lineage matching.
    """
    import time
    from concurrent.futures import as_completed

    if not downloaded:
        return []
    workers = max(1, min(len(downloaded), _ANALYSIS_WORKERS))
    started_at = time.monotonic()
    ordered: list[dict | None] = [None] * len(downloaded)
    completed = 0
    failed = 0

    def _finish(index: int, result: dict | None) -> None:
        nonlocal completed, failed
        ordered[index] = result
        completed += 1
        if result is None:
            failed += 1
        _analysis_progress_update(
            completed=completed, total=len(downloaded),
            failed=failed, elapsed_seconds=time.monotonic() - started_at,
        )

    if workers == 1:
        for index, item in enumerate(downloaded):
            _finish(index, _analyze_one_source(item))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_analyze_one_source, item): index
                for index, item in enumerate(downloaded)
            }
            for future in as_completed(futures):
                _finish(futures[future], future.result())
    return [result for result in ordered if result is not None]

def _note_no_rides(videos: list[dict], clip_analyses: list[dict]) -> None:
    global no_rides
    no_rides = len(clip_analyses) == len(videos)


def _finish_sources(clip_analyses: list[dict]) -> None:
    """Close the sources of this run. One whose reel could not be rendered stays waiting for the next run."""
    unrendered = _render_failures.sources()
    for ca in clip_analyses:
        try: os.remove(ca["path"])
        except OSError: pass
        if ca["path"] in unrendered:
            print(f"⚠️ '{ca['meta']['name']}' stays waiting: its reel could not be rendered")
            continue
        mark_as_processed(ca["meta"]["id"])


def _process_clips_session(videos: list[dict]) -> int:
    print(f"\n{'='*60}")
    print(f"🎬 Clips session: {len(videos)} clip(s)")
    print(f"{'='*60}")
    workers = min(len(videos), _MAX_DL_WORKERS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        dl_results = list(pool.map(_download_one, videos))
    downloaded = [r for r in dl_results if r is not None]
    clip_analyses = _remember_activity(_analyze_downloaded(downloaded))
    _qualification.fault("after_analysis")
    if not clip_analyses:
        print("⚠️ No clips downloaded or analyzed — nothing to process")
        return 0
    activity = _dominant_activity(clip_analyses)
    print(f"\n🔍 Clustering {len(clip_analyses)} clip(s) by person identity...")
    clusters = cluster_clips(keep_established_rides(clip_analyses))
    if not clusters:
        print("⚠️ No persons identified across clips")
        _note_no_rides(videos, clip_analyses)
        for ca in clip_analyses:
            try: os.remove(ca["path"])
            except OSError: pass
            mark_as_processed(ca["meta"]["id"])
        return 0
    print(f"👥 Found {len(clusters)} unique person(s)")
    fn_to_id = {Path(ca["path"]).name: ca["meta"]["id"] for ca in clip_analyses}
    drafts = _compile_clusters(clusters, activity, fn_to_id)
    _drain_and_flag(fn_to_id)
    _finish_sources(clip_analyses)
    return drafts


def _process_mixed_session(videos: list[dict]) -> int:
    long_videos = [v for v in videos if _safe_size(v) > _LARGE_FILE_BYTES]
    short_clips = [v for v in videos if _safe_size(v) <= _LARGE_FILE_BYTES]
    print(f"\n{'='*60}")
    print(f"🎬 Mixed session: {len(long_videos)} long + {len(short_clips)} short clip(s)")
    print(f"{'='*60}")
    for v in videos:
        label = "long" if _safe_size(v) > _LARGE_FILE_BYTES else "clip"
        print(f"  📥 [{label}] {v['name']}")
    workers = min(len(videos), _MAX_DL_WORKERS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        dl_results = list(pool.map(_download_one, videos))
    downloaded = [r for r in dl_results if r is not None]
    clip_analyses = _remember_activity(_analyze_downloaded(downloaded))
    _qualification.fault("after_analysis")
    if not clip_analyses:
        print("⚠️ No files downloaded or analyzed — nothing to process")
        return 0
    activity = _dominant_activity(clip_analyses)
    print(f"\n🔍 Clustering {len(clip_analyses)} source(s) by person identity...")
    clusters = cluster_clips(keep_established_rides(clip_analyses))
    if not clusters:
        print("⚠️ No persons identified across sources")
        _note_no_rides(videos, clip_analyses)
        for ca in clip_analyses:
            try: os.remove(ca["path"])
            except OSError: pass
            mark_as_processed(ca["meta"]["id"])
        return 0
    print(f"👥 Found {len(clusters)} unique person(s)")
    fn_to_id = {Path(ca["path"]).name: ca["meta"]["id"] for ca in clip_analyses}
    drafts = _compile_clusters(clusters, activity, fn_to_id)
    _drain_and_flag(fn_to_id)
    _finish_sources(clip_analyses)
    return drafts


def main() -> None:
    if "--feedback-stats" in sys.argv:
        stats = _feedback_stats()
        print("\n🏷️  Feedback database stats:")
        print(f"   Total approvals: {stats['total_approvals']}")
        for sport, count in sorted(stats["by_sport"].items()):
            print(f"   {sport}: {count} approval(s)")
        print(f"   Last approval: {stats['last_approval']}")
        return

    print("\n🎬 D to R Pipeline — Phase 1: Ingest & Draft")
    print(f"📁 Tmp dir: {config.TMP_DIR}")

    _retry_pending_uploads()
    _check_disk_space()

    # Operator "send back for re-edit" requests: re-queue sources + inject notes
    reprocess_note_keys = _handle_reprocess_requests()

    new_videos = get_new_videos()
    if not new_videos:
        print("✅ No new videos — exiting")
        global no_input
        no_input = True
        mark_run(status="no_input", stage="no_input", progress=1.0)
        return

    from integrations.reel_store import write_pipeline_status
    write_pipeline_status("downloading", 0.05, video_count=len(new_videos))

    mode = _classify_input(new_videos)
    print(f"📋 Mode: {mode} ({len(new_videos)} video(s))")

    write_pipeline_status("analyzing", 0.20, mode=mode)

    if mode == "long_video":
        drafts = _process_long_video(new_videos[0])
    elif mode == "mixed_session":
        drafts = _process_mixed_session(new_videos)
    else:
        drafts = _process_clips_session(new_videos)

    if drafts:
        write_pipeline_status("done", 1.0, drafts_created=drafts)
        print(f"\n✅ {drafts} draft(s) uploaded to REVIEW folder")
        print("   Review in Drive, then run:  python deliver.py")
    else:
        print("\n⚠️ No drafts produced")

    # Reprocess-specific operator notes were applied this run — clear them so
    # they don't leak into unrelated future sessions, and close the requests.
    if reprocess_note_keys:
        from pipeline.stages.feedback import clear_operator_note
        for key in reprocess_note_keys:
            clear_operator_note(key)
    if _QUEUED_REPROCESS:
        try:
            from integrations.reel_store import close_reprocess_requests
            from pipeline.publishable_reel_policy import _read_manifest
            written = close_reprocess_requests(reprocess_verdicts(_QUEUED_REPROCESS, _read_manifest()),
                                               os.getenv("PIPELINE_RUN_ID") or None)
            for req_id, status in written.items():
                print(f"  🔁 reprocess request {req_id[:8]}: {status}")
        except Exception as exc:
            logger.warning("Reprocess requests were not closed: %s", exc)
        finally:
            _QUEUED_REPROCESS.clear()

    logger.info("Phase 1 complete. Videos: %d, Drafts: %d", len(new_videos), drafts)
