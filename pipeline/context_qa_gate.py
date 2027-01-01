"""Run-level context QA gate.

Evaluates all draft candidates in one run before upload and injects edit/source
context into reel QA so the judge sees the JSON decisions behind the draft.
"""
from __future__ import annotations

import json
from integrations import event_funnel as _funnel
from pipeline import publishable_pending_scope as _pending_scope, reel_backup
from pipeline.draft_identity_metadata import athlete_key_of
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

_INSTALLED_FLAG = "_sportreel_context_qa_gate_installed"
_QA_WRAPPED = "_sportreel_context_qa_gate_wrapped_qa"


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _src(event: dict[str, Any]) -> str:
    return str(event.get("_src") or event.get("source") or event.get("source_video") or event.get("video") or "")


def _event_id(event: dict[str, Any], index: int) -> str:
    return str(event.get("event_id") or event.get("id") or f"event_{index:03d}")


def _fingerprint(event: dict[str, Any]) -> str:
    for key in ("event_fingerprint", "fingerprint", "visual_hash", "clip_hash"):
        value = event.get(key)
        if value:
            return str(value)
    return ""


def _bucket_time(value: Any) -> int:
    return int(round(_num(value) * 2))


def event_window_key(event: dict[str, Any], index: int) -> tuple[Any, ...]:
    fp = _fingerprint(event)
    if fp:
        return ("fp", fp)
    source = _src(event)
    start = event.get("final_cut_start") if event.get("final_cut_start") is not None else event.get("start")
    end = event.get("final_cut_end") if event.get("final_cut_end") is not None else event.get("end")
    if source:
        return ("window", source, _bucket_time(start), _bucket_time(end), str(event.get("track_id") or ""))
    return ("event", _event_id(event, index), _bucket_time(start), _bucket_time(end))


def draft_fingerprint(events: list[dict[str, Any]]) -> tuple[tuple[Any, ...], ...]:
    return tuple(sorted(event_window_key(event, idx) for idx, event in enumerate(events) if not event.get("_teaser")))


def draft_quality(events: list[dict[str, Any]]) -> float:
    total = 0.0
    for event in events:
        if event.get("_teaser"):
            continue
        visible = max(0.0, min(1.0, _num(event.get("visible_ratio"), 1.0)))
        confidence = max(0.0, min(1.0, _num(event.get("perception_confidence"), _num(event.get("confidence"), 1.0))))
        total += _num(event.get("score")) + visible + confidence
    return total


def build_qa_package(reel_path: str, draft_name: str, events: list[dict[str, Any]], source_quality: dict[str, Any]) -> dict[str, Any]:
    return {
        "reel_path": reel_path,
        "draft_name": draft_name,
        "fingerprint": draft_fingerprint(events),
        "quality": draft_quality(events),
        "events": events,
        "source_quality": source_quality,
        "source_windows": [
            {
                "event_id": _event_id(event, idx),
                "source": _src(event),
                "start": event.get("start"),
                "end": event.get("end"),
                "final_cut_start": event.get("final_cut_start"),
                "final_cut_end": event.get("final_cut_end"),
                "track_id": event.get("track_id"),
                "fingerprint": _fingerprint(event),
            }
            for idx, event in enumerate(events)
            if not event.get("_teaser")
        ],
    }


def _lead_in_seconds(event: dict[str, Any]) -> float | None:
    try:
        lead = float(event.get("start_before_setup_lead_in")) - float(event.get("start"))
    except (TypeError, ValueError):
        return None
    return round(lead, 2) if lead > 0.05 else None


def build_edit_context(reel_path: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    windows = []
    for idx, event in enumerate(events or []):
        if event.get("_teaser"):
            continue
        windows.append({
            "event_id": _event_id(event, idx),
            "source": _src(event),
            "source_start": event.get("start"),
            "source_end": event.get("end"),
            "final_cut_start": event.get("final_cut_start"),
            "final_cut_end": event.get("final_cut_end"),
            # Seconds of catch/pop-up the cut opens with before the athlete stands (extend_to_setup).
            "setup_lead_in_sec": _lead_in_seconds(event),
            "rendered_timeline_start": event.get("rendered_timeline_start"),
            "rendered_timeline_end": event.get("rendered_timeline_end"),
            "track_id": event.get("track_id"),
            "identity_gate": event.get("identity_gate"),
            "multi_person_clip_gate": event.get("multi_person_clip_gate"),
            "subject_isolation_gate": event.get("subject_isolation_gate"),
            "cut_window_status": event.get("cut_window_evidence_status"),
            "duplicate_evidence": event.get("dedup_dropped_duplicates", []),
        })
    return {"reel": reel_path, "source_windows": windows}


def _context_prompt(context: dict[str, Any]) -> str:
    compact = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return "\nEDIT_SOURCE_CONTEXT_JSON:\n" + compact + "\nJudge the final draft against these source windows: identity continuity, early cuts, repeated source windows, and subject isolation."


def _qa_gate_with_edit_context(orchestrator: Any, reels, events_out, sport, athlete_label, recompile, **kwargs):
    from pipeline.stages import analyzer
    context_by_reel = {reel: build_edit_context(reel, events) for reel, events in events_out}
    events_map = {reel: list(events or []) for reel, events in events_out}
    original_check = analyzer.qa_check_reel

    def contextual_check(reel, *args, **kwargs):
        ctx = context_by_reel.get(reel)
        if ctx:
            kwargs["athlete_label"] = str(kwargs.get("athlete_label", "")) + _context_prompt(ctx)
        qa_sig = None
        try:
            from pipeline.render_qa_cache import compute_qa_signature, get_cached_qa_result, put_cached_qa_result
            qa_sig = compute_qa_signature(
                reel,
                events=events_map.get(reel, []),
                sport=str(sport or ""),
                athlete_label=str(athlete_label or ""),
            )
            cached = get_cached_qa_result(qa_sig)
            if cached is not None:
                try:
                    from pipeline.publishable_qa_evidence import record_qa_result
                    record_qa_result(reel, cached)
                except Exception:
                    pass
                return cached
        except Exception:
            qa_sig = None
        result = original_check(reel, *args, **kwargs)
        if qa_sig is not None and isinstance(result, dict):
            try:
                from pipeline.render_qa_cache import put_cached_qa_result
                put_cached_qa_result(qa_sig, result)
            except Exception:
                pass
        return result

    analyzer.qa_check_reel = contextual_check
    try:
        # Forward invocation_id so QA activates exactly the scope its render registered.
        return orchestrator._qa_gate(reels, events_out, sport, athlete_label, recompile, **kwargs)
    finally:
        analyzer.qa_check_reel = original_check


def _duplicate_detail(dropped: dict[str, Any], kept: dict[str, Any]) -> dict[str, Any]:
    return {
        "reason": "duplicate_rendered_draft",
        "defect_type": "DUPLICATE_DRAFT",
        "blocking": True,
        "dropped_draft": dropped["draft_name"],
        "kept_draft": kept["draft_name"],
        "dropped_source_windows": dropped["source_windows"],
        "kept_source_windows": kept["source_windows"],
    }


def _attach_duplicate_detail(events: list[dict[str, Any]], detail: dict[str, Any]) -> list[dict[str, Any]]:
    if not events:
        return events
    first = {**events[0], "dedup_dropped_duplicates": [*(events[0].get("dedup_dropped_duplicates", []) or []), detail]}
    return [first, *events[1:]]


def filter_duplicate_draft_candidates(pending: list[tuple[str, str]], pending_meta: list[tuple[str, str, list[dict[str, Any]], dict[str, Any]]]) -> tuple[list[tuple[str, str]], list[tuple[str, str, list[dict[str, Any]], dict[str, Any]]], list[dict[str, Any]]]:
    packages = [build_qa_package(reel, name, events, src_q) for reel, name, events, src_q in pending_meta]
    keep_by_fp: dict[tuple[tuple[Any, ...], ...], int] = {}
    dropped: list[dict[str, Any]] = []
    for idx, package in enumerate(packages):
        fp = package["fingerprint"]
        if not fp:
            keep_by_fp[(("empty", idx),)] = idx
        elif fp not in keep_by_fp:
            keep_by_fp[fp] = idx
        else:
            kept_idx = keep_by_fp[fp]
            kept = packages[kept_idx]
            if package["quality"] > kept["quality"]:
                dropped.append(_duplicate_detail(kept, package))
                keep_by_fp[fp] = idx
            else:
                dropped.append(_duplicate_detail(package, kept))
    kept_indices = set(keep_by_fp.values())
    by_kept_name: dict[str, list[dict[str, Any]]] = {}
    for detail in dropped:
        by_kept_name.setdefault(detail["kept_draft"], []).append(detail)
    filtered_pending: list[tuple[str, str]] = []
    filtered_meta: list[tuple[str, str, list[dict[str, Any]], dict[str, Any]]] = []
    for idx, meta in enumerate(pending_meta):
        if idx not in kept_indices:
            continue
        reel, name, events, src_q = meta
        for detail in by_kept_name.get(name, []):
            events = _attach_duplicate_detail(events, detail)
        filtered_pending.append(pending[idx])
        filtered_meta.append((reel, name, events, src_q))
    return filtered_pending, filtered_meta, dropped


def _annotate_subject_gates(events: list[dict[str, Any]], source_video: str, athlete_label: str) -> list[dict[str, Any]]:
    from pipeline.multi_person_clip_gate import annotate_multi_person_events
    from pipeline.subject_gate_policy import annotate_subject_events
    if not events:
        return []
    annotated: list[dict[str, Any]] = []
    for ev in events:
        ev_src = str(
            (ev.get("_src") if isinstance(ev, dict) else "")
            or (ev.get("source_video") if isinstance(ev, dict) else "")
            or (ev.get("source") if isinstance(ev, dict) else "")
            or (ev.get("video") if isinstance(ev, dict) else "")
            or source_video
            or ""
        )
        annotated.extend(annotate_subject_events([ev], source_video=ev_src, athlete_label=athlete_label))
    return annotate_multi_person_events(annotated, athlete_label)


def _has_subject_gate_defect(events: list[dict[str, Any]]) -> bool:
    from pipeline.multi_person_clip_gate import has_multi_person_defect
    from pipeline.subject_gate_policy import has_subject_isolation_defect
    return has_multi_person_defect(events) or has_subject_isolation_defect(events)


def _restore_render_scope(replaced: str | None, sport: str, athlete_label: str, invocation_id: str) -> None:
    """Register the first render again after its replacement failed, so its QA finds the render it belongs to."""
    if not replaced:
        return
    from pipeline import publishable_reel_policy as policy

    _pending_scope.discard_pending_scope(invocation_id=invocation_id)
    token = _pending_scope.create_pending_scope(sport, athlete_label, invocation_id=invocation_id)
    for store in (policy._PENDING_EVENT_LINEAGE, policy._PENDING_VARIANT_FAILURES):
        if replaced in store:
            store[token] = store.pop(replaced)


def events_activity(events: list[dict], batch_activity: str) -> str:
    """The sport of these events' own recordings; the batch's most common one when they do not say."""
    from collections import Counter
    known = Counter(str(e["source_activity"]) for e in events if isinstance(e, dict) and e.get("source_activity"))
    return known.most_common(1)[0][0] if known else batch_activity


def _patch_orchestrator(orchestrator: Any) -> None:
    if getattr(orchestrator, _INSTALLED_FLAG, False):
        return

    def compile_clusters_with_context_qa(clusters: list[dict], batch_activity: str, fn_to_id: dict[str, str] | None = None) -> int:
        try:
            from pipeline.real_identity_gate import enforce_identity_gate
            clusters = enforce_identity_gate(clusters)
        except Exception as exc:
            raise RuntimeError(
                "real identity gate failed before context QA; refusing fail-open compilation"
            ) from exc
        try:
            from pipeline import identity_trace
            identity_trace.record_layer("compile", clusters)
        except Exception:  # observational only
            pass
        pending: list[tuple[str, str]] = []
        pending_meta: list[tuple[str, str, list[dict], dict]] = []
        fn_to_id = fn_to_id or {}

        def _finish_cluster(cluster: dict, reels: list[str], events_out: list, source_video: str,
                            source_quality: dict, all_events: list[dict]) -> tuple[list, list]:
            """QA gate + draft naming for one rendered cluster. Runs on the QA worker while the next cluster renders."""
            from integrations import qualification as _qualification
            activity = events_activity(all_events, batch_activity)
            _qualification.fault("before_qa")          # Gate A: honoured only in a qualification run
            inv_id = str(cluster.get("invocation_id") or "")
            # No `except TypeError` legacy retries here: every editor wrapper forwards **kwargs, and a retry
            # without invocation_id re-rendered the whole reel and broke the render-to-QA scope contract
            # (run 42474968394: "unknown render invocation_id").
            def _recompile(evs: list[dict], out: list) -> list[str]:
                result = orchestrator.compile_multi_source_reel(
                    orchestrator._group_appearances(evs),
                    sport=activity,
                    athlete_label=cluster.get("description", ""),
                    _events_out=out,
                    invocation_id=inv_id,
                )
                out[:] = [(reel, _annotate_subject_gates(events, source_video, str(cluster.get("description", "")))) for reel, events in out]
                return result

            # PA-08: When a multi-clip athlete cluster contains both clean clip(s) and clip(s) failing the
            # subject isolation / multi-person gate (e.g. 0097 clean + 0115 PRIMARY_ACTOR_UNCLEAR), quarantine
            # only the defective clip(s) and recompile the clean clip(s) rather than withholding the whole athlete.
            annotated_all = _annotate_subject_gates(all_events, source_video, str(cluster.get("description", "")))
            non_teaser_all = [ev for ev in annotated_all if isinstance(ev, dict) and not ev.get("_teaser")]
            if len(non_teaser_all) > 1:
                clean_evs = [ev for ev in non_teaser_all if not _has_subject_gate_defect([ev])]
                bad_evs = [ev for ev in non_teaser_all if _has_subject_gate_defect([ev])]
                if clean_evs and bad_evs:
                    clean_out: list[tuple[str, list[dict]]] = []
                    previous = reel_backup.set_aside(reels)
                    replaced = None
                    try:
                        # The first render registered this invocation; its replacement registers it again.
                        replaced = _pending_scope.discard_pending_scope(invocation_id=inv_id)
                        clean_reels = _recompile(clean_evs, clean_out)
                    except Exception as exc:  # noqa: BLE001 - keep the first render, which the gates then block
                        print(f"  ⚠️  Could not re-render the reel without the unclear ride(s): {type(exc).__name__}: {exc}")
                        clean_reels = []
                    if clean_reels:
                        reel_backup.discard(previous)
                        cluster.setdefault("_quarantined_subject_gate_events", []).extend(bad_evs)
                        for ev in bad_evs:
                            why = sorted({str(r) for gate in ("subject_isolation_gate", "multi_person_clip_gate")
                                          for r in (ev.get(gate) or {}).get("ambiguity_reasons") or []})
                            _funnel.record_left_out(_src(ev), ev, "primary_actor_not_told_apart", detail=why)
                            print(f"  ✂️  Left out of the reel (athlete not told apart): {os.path.basename(_src(ev))} "
                                  f"{_num(ev.get('start')):.1f}-{_num(ev.get('end')):.1f}s {', '.join(why)}")
                        reels = clean_reels
                        events_out = clean_out
                        all_events = clean_evs
                    else:
                        reel_backup.restore(previous)
                        _restore_render_scope(replaced, activity, str(cluster.get("description", "")), inv_id)

            reels, events_by_reel, flagged = _qa_gate_with_edit_context(
                orchestrator,
                reels,
                events_out,
                activity,
                cluster.get("description", ""),
                _recompile,
                invocation_id=inv_id,
            )
            flagged_set = set(flagged or [])
            for reel in reels:
                reel_events = _annotate_subject_gates(events_by_reel.get(reel, all_events), source_video, str(cluster.get("description", "")))
                events_by_reel[reel] = reel_events
                if _has_subject_gate_defect(reel_events):
                    flagged_set.add(reel)
            flagged = flagged_set
            sources = [{"id": fn_to_id.get(Path(app["path"]).name, ""), "name": Path(app["path"]).name} for app in cluster.get("appearances", [])]
            clean_count = sum(1 for r in reels if "_music" not in os.path.basename(r))
            clean_idx = 0
            out_pending: list = []
            out_meta: list = []
            for reel in reels:
                is_music = "_music" in os.path.basename(reel)
                if not is_music:
                    clean_idx += 1
                part_label = f" (part {clean_idx})" if clean_count > 1 else ""
                music_label = " (music)" if is_music else ""
                qa_label = " QA-FLAGGED" if reel in flagged else ""
                name = _proposed_draft_name(orchestrator, str(cluster.get("description", "")), part_label + music_label + qa_label)
                reel_events = events_by_reel.get(reel, all_events)
                # PA-13: the draft keeps the name its canonical reel (source content + person, part, variant) first
                # received, whatever the model's description or the date is on a retry.
                name = _ledger_assign(cluster, clean_idx, is_music, name, reel, reel_events, reel in flagged)
                # The subject gates above run after the manifest recorded the final-QA verdict. A draft the gate
                # blocks must reach the manifest (and draft_publishability) as not publishable, before upload.
                from pipeline.publishable_reel_policy import mark_qa_gate_blocked, qa_gate_block_reasons
                gate_reasons = qa_gate_block_reasons(reel_events)
                if gate_reasons or reel in flagged:
                    mark_qa_gate_blocked(reel, gate_reasons or ["QA_FLAGGED"])
                out_pending.append((reel, name))
                out_meta.append((reel, name, reel_events, source_quality))
                orchestrator._record_draft_sources(name, sources, activity, str(cluster.get("description", "")), athlete_key_of(reel_events))
            return out_pending, out_meta

        # Reel QA is a network wait on the model (little CPU); rendering is CPU-bound ffmpeg. With QA_OVERLAP on
        # (default) cluster N's QA runs on one worker thread while cluster N+1 renders. One QA at a time, results
        # gathered in cluster order, so drafts, names and lineage are identical to the serial loop.
        overlap = os.getenv("QA_OVERLAP", "1").strip().lower() not in {"0", "false", "no", "off"}
        qa_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reel-qa") if overlap else None
        finished: list = []
        try:
            for ci, cluster in enumerate(clusters):
                if qa_pool is not None:
                    for done_item in finished:
                        if done_item.done():
                            done_item.result()
                orchestrator._write_status("editing", 0.30 + 0.15 * (ci / max(1, len(clusters))), cluster=f"{ci + 1}/{len(clusters)}", athlete=str(cluster.get("description", ""))[:60])
                first_path = cluster["appearances"][0]["path"] if cluster.get("appearances") else None
                source_video = str(first_path or "")
                source_quality = orchestrator._get_source_info(first_path) if first_path else {}
                all_events: list[dict] = []
                for app in cluster.get("appearances", []):
                    app_path = str(app.get("path") or "")
                    for ev in app.get("events", []):
                        if isinstance(ev, dict) and app_path and not ev.get("_src"):
                            ev["_src"] = app_path
                        all_events.append(ev)
                import uuid as _uuid
                activity = events_activity(all_events, batch_activity)
                inv_id = str(cluster.get("invocation_id") or f"inv_{ci}_{_uuid.uuid4().hex[:8]}")
                cluster["invocation_id"] = inv_id
                events_out: list[tuple[str, list[dict]]] = []
                reels = orchestrator.compile_multi_source_reel(
                    cluster.get("appearances", []),
                    sport=activity,
                    athlete_label=cluster.get("description", ""),
                    _events_out=events_out,
                    invocation_id=inv_id,
                )
                events_out = [(reel, _annotate_subject_gates(events, source_video, str(cluster.get("description", "")))) for reel, events in events_out]
                args = (cluster, reels, events_out, source_video, source_quality, all_events)
                if qa_pool is None:
                    finished.append(_finish_cluster(*args))
                else:
                    finished.append(qa_pool.submit(_finish_cluster, *args))
            for item in finished:
                cluster_pending, cluster_meta = item.result() if qa_pool is not None else item
                pending.extend(cluster_pending)
                pending_meta.extend(cluster_meta)
        finally:
            if qa_pool is not None:
                qa_pool.shutdown(wait=True)
        pending, pending_meta, dropped = filter_duplicate_draft_candidates(pending, pending_meta)
        for detail in dropped:
            print(f"  Context QA blocked duplicate draft {detail['dropped_draft']} -> kept {detail['kept_draft']}")

        def _upload_one(args: tuple[str, str]) -> bool:
            reel_path, name = args
            try:
                _ledger_upload(orchestrator, reel_path, name)
                from integrations import qualification as _qualification
                _qualification.fault("after_first_upload")  # Gate A: honoured only in a qualification run
                return True
            except Exception as exc:
                os.makedirs(orchestrator.config.PENDING_UPLOADS_DIR, exist_ok=True)
                staged = os.path.join(orchestrator.config.PENDING_UPLOADS_DIR, os.path.basename(reel_path))
                ledger_ctx = _LEDGER_CTX.pop(reel_path, None)
                try:
                    orchestrator.shutil.move(reel_path, staged)
                    with open(staged + ".name", "w", encoding="utf-8") as f:
                        f.write(name)
                    if ledger_ctx:
                        import json as _json
                        with open(staged + ".ledger.json", "w", encoding="utf-8") as lf:
                            _json.dump(ledger_ctx, lf)
                    orchestrator.logger.error("Upload failed for '%s' — staged at %s for next run", name, staged)
                    print("Upload failed — reel saved to pending_uploads/ for next run")
                except Exception:
                    orchestrator.logger.error("Could not stage reel %s — reel lost: %s", reel_path, exc)
                return False
            finally:
                try:
                    if os.path.exists(reel_path):
                        os.remove(reel_path)
                except OSError:
                    pass

        if not pending:
            return 0
        workers = min(len(pending), orchestrator._MAX_UL_WORKERS)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_upload_one, pending))
        total = len(pending)
        for idx, ((_, name), ok, (_, _, events, src_q)) in enumerate(zip(pending, results, pending_meta), start=1):
            if ok:
                orchestrator._save_reel_metadata(name, events_activity(events, batch_activity), events, src_q)
                try:
                    from integrations.reel_store import write_pipeline_status
                    write_pipeline_status("uploading", 0.50 + 0.40 * (idx / total), uploaded=idx, total=total, reel_name=name)
                except Exception:
                    pass
        return sum(results)

    orchestrator._compile_clusters = compile_clusters_with_context_qa
    setattr(orchestrator, _INSTALLED_FLAG, True)


def _wrap_existing_hook() -> bool:
    policy = sys.modules.get("pipeline.qa_gate_policy")
    if policy is None or getattr(policy, _QA_WRAPPED, False):
        return False
    original = getattr(policy, "_patch_orchestrator", None)
    if original is None:
        return False

    def patch_both(orchestrator: Any) -> None:
        original(orchestrator)
        _patch_orchestrator(orchestrator)

    policy._patch_orchestrator = patch_both
    setattr(policy, _QA_WRAPPED, True)
    return True



# ---------------------------------------------------------------------------------------------------------------
# PA-13 draft ledger (pipeline.draft_ledger): stable draft names and idempotent, revisioned uploads
# ---------------------------------------------------------------------------------------------------------------
_LEDGER_CTX: dict[str, dict[str, Any]] = {}


def _proposed_draft_name(orchestrator, description: str, labels: str) -> str:
    """The legacy proposed name (description + labels + today). Inside a qualification run only, Gate A can make a
    retry propose a different description / date (integrations.qualification.draft_name_perturbation)."""
    from integrations import qualification

    suffix, day = qualification.draft_name_perturbation()
    name = orchestrator._safe_draft_name(description + (f" {suffix}" if suffix else "") + labels)
    if day and len(name) > 13 and name[-13] == "_" and name[-12:-4].isdigit():
        name = name[:-12] + day + ".mp4"
    return name


def _ledger_assign(cluster: dict, part_index: int, is_music: bool, proposed: str, reel: str,
                   events: list[dict], flagged: bool) -> str:
    from pipeline import draft_ledger

    store = draft_ledger.default_store()
    if store is None:
        return proposed
    try:
        apps = cluster.get("appearances", []) or []
        cid = draft_ledger.canonical_reel_id(apps, part_index=part_index or 1, variant="music" if is_music else "clean")
        run_id = os.getenv("SPORTREEL_QUALIFICATION_RUN_ID") or os.getenv("GITHUB_RUN_ID") or os.getenv("PIPELINE_RUN_ID", "")
        members = sorted({draft_ledger._source(a.get("path")) + "::" + draft_ledger._person(a) for a in apps})
        name = draft_ledger.assign_name(store, cid, Path(proposed).name, run_id=run_id, members=members)
        _LEDGER_CTX[reel] = {"cid": cid, "plan": draft_ledger.plan_digest(events), "run_id": run_id,
                             "qa_verdict": "FLAGGED" if flagged else "PASS", "members": members}
        if name != Path(proposed).name:
            print(f"  📒 draft ledger: {cid} keeps its draft name {name} (proposed {proposed})")
        return name
    except Exception as exc:  # noqa: BLE001 - a ledger failure falls back to the legacy name, never drops a reel
        print(f"  ⚠️  draft ledger unavailable for this reel ({exc}); legacy draft name kept")
        _LEDGER_CTX.pop(reel, None)
        return proposed


def _ledger_upload(orchestrator, reel_path: str, name: str) -> None:
    from pipeline import draft_ledger

    ctx = _LEDGER_CTX.get(reel_path)
    store = draft_ledger.default_store(orchestrator.upload_draft) if ctx else None
    if store is None:
        orchestrator.upload_draft(reel_path, name)
        _LEDGER_CTX.pop(reel_path, None)
        return
    outcome = draft_ledger.publish(store, cid=ctx["cid"], draft_name=name, plan=ctx["plan"], render_path=reel_path,
                                   run_id=ctx["run_id"], qa_verdict=ctx["qa_verdict"], members=ctx["members"])
    _LEDGER_CTX.pop(reel_path, None)
    print(f"  📒 {outcome.action}: {outcome.draft_name} revision {outcome.revision}")
    if outcome.action != "UPLOADED":
        # No upload ran, so the upload wrapper did not record this reel. Without the record the run counts as having
        # produced nothing and fails, and the file keeps the approval state of the earlier run.
        from pipeline.publishable_reel_policy import mark_upload_result
        mark_upload_result(reel_path, outcome.draft_name, storage_object_id=outcome.key)

def install() -> None:
    module = sys.modules.get("pipeline.orchestrator")
    if module is not None:
        _patch_orchestrator(module)
        return
    if _wrap_existing_hook():
        return
    import pipeline.qa_gate_policy as policy
    policy.install()
    _wrap_existing_hook()
