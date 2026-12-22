"""Supabase integration Ã¢â‚¬â€ publish reels and track pipeline status."""

import logging
from typing import Any
from pathlib import Path
from uuid import uuid4

from integrations.pg_client import Client, create_pg_client as create_client
import config

logger = logging.getLogger(__name__)

_client: Client | None = None
_ACTIVE_REEDIT_STATUSES = ("qa_blocked", "pending", "queued")



def _database_key() -> str:
    """Strict inference uses the least-privilege inference key when configured (pipeline.inference_memory_policy)."""
    from pipeline import inference_memory_policy
    return inference_memory_policy.database_key(config.SUPABASE_SERVICE_KEY, getattr(config, "SUPABASE_INFERENCE_KEY", ""))

def _supabase() -> Client:
    global _client
    if _client is None:
        _client = create_client(config.SUPABASE_URL, _database_key())
    from integrations import qualification
    return qualification.guard_supabase(_client)   # qualification runs: reads only, writes go to the ledger


def _get_drive_recording_date(file_id: str) -> str:
    """Return YYYY-MM-DD from Drive file createdTime metadata."""
    from integrations.drive import _get_drive_service
    svc = _get_drive_service()
    meta = svc.files().get(fileId=file_id, fields="createdTime").execute()
    return meta["createdTime"][:10]


def _resolve_athlete(athlete_key: str | None, description: str) -> str | None:
    """Persistent athlete id for a pipeline athlete key (`<recording date>:<run athlete id>`).

    Reels cut from one session for one athlete share the key, so they share the athlete. A new key gets a
    new athlete; joining athletes across sessions is an operator decision (web-api athletes merge), never
    automatic: clothing and boards change between days and the product does not use biometrics.
    """
    if not athlete_key:
        return None
    known = (_supabase().table("reels").select("athlete_id").eq("athlete_key", athlete_key)
             .not_.is_("athlete_id", "null").limit(1).execute())
    if known.data:
        return known.data[0]["athlete_id"]
    athlete_id = str(uuid4())
    _supabase().table("athletes").insert({"id": athlete_id, "label": (description or "")[:200]}).execute()
    return athlete_id


REEL_FILES_PREFIX = "reels/"


def _store_reel_file(local_path: str, key: str) -> None:
    """Store a published reel file in R2. ``reels.storage_path`` / ``full_storage_path`` hold the exact object key,
    because the web API signs that value as it is; the prefix is the one the operator storage cleanup manages."""
    from integrations import r2_storage
    r2_storage.upload_object(local_path, key, content_type="video/mp4")


def lookup_draft_record(draft_name: str) -> dict:
    """The pipeline's own record of a draft (sport, athlete description, athlete key).

    Delivery runs in a different job from the pipeline, so the pipeline's local reels_metadata.json is not
    there; without this every Discover reel was published as sport "unknown" with no description.
    """
    try:
        res = (_supabase().table("drafts").select("*").eq("draft_name", draft_name).limit(1).execute())
    except Exception as exc:
        logger.warning("Draft record lookup failed for %s: %s", draft_name, exc)
        return {}
    return dict(res.data[0]) if res.data else {}


def publish_reel_approved(
    preview_path: str,
    draft_name: str,
    drive_file_id: str,
    reel_meta: dict,
    full_path: str | None = None,
    preview_duration: float | None = None,
    full_duration: float | None = None,
    athlete_key: str | None = None,
) -> str:
    """Publish an approved reel to Discover at approval time. Returns the new reel_id (UUID string).

    Two objects go to R2 under `reels/`:
      - the preview (short, small, watermarked): `storage_path`, the only file Discover ever streams;
      - the clean full-length reel (`full_path`): `full_storage_path`, signed only after a verified payment.
    """
    # R2 object keys are not Google Drive file IDs. Prefer explicit metadata,
    # then a date encoded in the draft name. Drive keeps its authoritative
    # createdTime lookup.
    if str(drive_file_id).startswith(("approved/", "pending_payment/", "review/", "processed/", "raw/")):
        from datetime import date
        import re
        match = re.search(r"(20\d{2}-\d{2}-\d{2})", draft_name) or re.search(r"_(20\d{2})(\d{2})(\d{2})(?:\D|$)", draft_name)
        encoded = None
        if match:
            encoded = match.group(1) if match.lastindex == 1 else "-".join(match.groups())
        recording_date = str(reel_meta.get("recording_date") or encoded or date.today().isoformat())
    else:
        recording_date = _get_drive_recording_date(drive_file_id)
    reel_id = str(uuid4())
    storage_path = f"{REEL_FILES_PREFIX}{recording_date}/{reel_id}_preview.mp4"
    full_storage_path = f"{REEL_FILES_PREFIX}{recording_date}/{reel_id}_full.mp4" if full_path else None

    # reels.stream_uid is UUID-typed, while Cloudflare Stream returns an opaque provider UID.
    # Discover serves the preview from R2, so Stream is not used here.
    stream_uid = None

    _store_reel_file(preview_path, storage_path)
    if full_path:
        _store_reel_file(full_path, full_storage_path)

    row = {
        "id": reel_id,
        "sport": reel_meta.get("sport", "unknown"),
        "athlete_desc": reel_meta.get("description", ""),
        "recording_date": recording_date,
        "stream_uid": stream_uid,
        "storage_path": storage_path,
        "source_video": draft_name,
        "status": "published",
        # The production column is UUID, the repository migrations define text without a default: a UUID fits both.
        "token": str(uuid4()),
    }
    if full_storage_path:
        scoped_key = f"{recording_date}:{athlete_key}" if athlete_key else None
        row.update({
            "full_storage_path": full_storage_path,
            "preview_duration_sec": preview_duration,
            "full_duration_sec": full_duration,
            "athlete_key": scoped_key,
            "athlete_id": _resolve_athlete(scoped_key, str(reel_meta.get("description", ""))),
        })
    _supabase().table("reels").insert(row).execute()

    return reel_id


def publish_reel(local_path: str, athlete_desc: str, sport: str, drive_file_id: str) -> str:
    """Upload reel to Cloudflare Stream + Supabase Storage, insert DB row. Returns share URL."""
    from integrations.cloudflare_stream import upload_to_stream

    recording_date = _get_drive_recording_date(drive_file_id)
    reel_id = str(uuid4())
    storage_path = f"{REEL_FILES_PREFIX}{recording_date}/{reel_id}.mp4"

    try:
        stream_uid = upload_to_stream(local_path)
    except Exception:
        logger.exception("Cloudflare Stream upload failed for %s", local_path)
        stream_uid = None

    _store_reel_file(local_path, storage_path)

    share_token = str(uuid4())
    _supabase().table("reels").insert({
        "id": reel_id,
        "sport": sport,
        "athlete_desc": athlete_desc,
        "recording_date": recording_date,
        "stream_uid": stream_uid,
        "storage_path": storage_path,
        "source_video": Path(local_path).name,
        "status": "published",
        "token": share_token,
    }).execute()

    domain = getattr(config, "APP_DOMAIN", "sportreel.app")
    return f"https://{domain}/reel/{share_token}"


def record_draft(draft_name: str, sources: list[dict],
                 sport: str, athlete_desc: str, athlete_key: str | None = None) -> None:
    """Upsert the draft Ã¢â€ â€™ raw-source mapping (drafts table). Enables operator
    reprocess requests to find which raw videos produced a given draft, and gives delivery the draft's sport,
    description and athlete key (delivery runs in another job)."""
    row = {
        "draft_name":   draft_name,
        "sources":      sources,
        "sport":        sport,
        "athlete_desc": athlete_desc,
    }
    if athlete_key:
        try:
            _supabase().table("drafts").upsert({**row, "athlete_key": athlete_key}).execute()
            return
        except Exception as exc:  # drafts.athlete_key not migrated yet: keep the reprocess mapping working
            logger.warning("Draft athlete key not recorded for %s: %s", draft_name, exc)
    _supabase().table("drafts").upsert(row).execute()


def lookup_draft_sources(draft_name: str) -> list[dict]:
    """Return [{"id": drive_file_id, "name": filename}] for a draft, or []."""
    res = (_supabase().table("drafts").select("sources")
           .eq("draft_name", draft_name).limit(1).execute())
    if res.data:
        return res.data[0].get("sources") or []
    return []


def upsert_draft_publishability(record: dict) -> None:
    """Persist the authoritative server-side approval contract for one REVIEW object.

    This write is product-critical. Callers must convert a failure into a blocked
    manifest outcome rather than allowing filename/client inference to approve it.
    """
    required = {"storage_object_id", "draft_name", "part_index", "manifest_revision"}
    missing = sorted(key for key in required if not str(record.get(key) or "").strip())
    if missing:
        raise ValueError(f"draft publishability record missing required fields: {missing}")
    payload = {
        **record,
        "technical_issues": [str(item) for item in record.get("technical_issues", []) or []],
        "approval_blocked_reasons": [
            str(item) for item in record.get("approval_blocked_reasons", []) or []
        ],
    }
    _supabase().table("draft_publishability").upsert(payload).execute()


REPLACEMENT_PENDING_REASON = "The REVIEW file is being replaced; final QA evidence for the new file is pending."


def revoke_draft_publishability(storage_object_id: str, reason: str = REPLACEMENT_PENDING_REASON) -> None:
    """Withdraw the previous run's approval authority for a REVIEW object that is about to be overwritten.

    R2 REVIEW objects are keyed by draft name, so a re-edit replaces the bytes under the same storage id. Until the
    new run writes its own row, the old PASS row must not describe the new bytes: the approval API refuses a draft
    whose authority is not publishable / QA-evidenced, and the Review screen shows `reason`. A failure raises, so the
    object is never replaced while its old authority could still be read as valid.
    """
    if not str(storage_object_id or "").strip():
        raise ValueError("storage_object_id required")
    (_supabase().table("draft_publishability")
     .update({"publishable": False, "qa_evidence_recorded": False, "qa_passed": False, "qa_verdict": None,
              "approval_blocked_reasons": [reason]})
     .eq("storage_object_id", storage_object_id).execute())


def _qa_defects(qa_gate: dict) -> list[dict]:
    defects = qa_gate.get("defects") or []
    return [item for item in defects if isinstance(item, dict)]


def _reasons_from_defects(defects: list[dict]) -> list[str]:
    """Derive human-readable block reasons straight from defects.

    Some QA gates (e.g. pipeline/multi_person_clip_gate.py) attach `defects`
    to the qa_gate dict without also setting `approval_blocked_reasons` or
    `review_required_reasons`. Without this fallback those blocks persist
    with an empty approval_blocked_reasons, even though real blocking
    defects exist.
    """
    reasons: list[str] = []
    for defect in defects:
        dtype = str(defect.get("type") or "QA_REVIEW_REQUIRED")
        note = str(defect.get("note") or "").strip()
        reason = f"{dtype}: {note}" if note else dtype
        if reason not in reasons:
            reasons.append(reason)
    return reasons


def _qa_reedit_notes(draft_name: str, qa_gate: dict) -> str:
    defects = _qa_defects(qa_gate)
    reasons = (
        qa_gate.get("approval_blocked_reasons")
        or qa_gate.get("review_required_reasons")
        or _reasons_from_defects(defects)
    )
    lines = [
        f"QA blocked draft: {draft_name}",
        "Regenerate this draft using the QA notes below and run QA again before approval.",
    ]
    if qa_gate.get("overall"):
        lines.append(f"Overall: {qa_gate.get('overall')}")
    for reason in reasons:
        text = str(reason).strip()
        if text:
            lines.append(f"- {text}")
    for defect in defects:
        dtype = str(defect.get("type") or "QA_REVIEW_REQUIRED")
        note = str(defect.get("note") or "").strip()
        at_seconds = defect.get("at_seconds")
        prefix = f"- {dtype}"
        if at_seconds is not None:
            prefix += f" at {at_seconds}s"
        lines.append(f"{prefix}: {note}" if note else prefix)
    return "\n".join(lines)[:2000]


def _active_reedit_task(draft_name: str) -> dict | None:
    for status in _ACTIVE_REEDIT_STATUSES:
        res = (_supabase().table("reprocess_requests")
               .select("id,status")
               .eq("draft_name", draft_name)
               .eq("status", status)
               .limit(1)
               .execute())
        if res.data:
            return res.data[0]
    return None


def upsert_qa_reedit_task(draft_name: str, qa_gate: dict, *, max_attempts: int = 3,
                          binding: dict | None = None) -> None:
    """Create or refresh an operator-visible QA re-edit task for a blocked draft.

    The task starts as status='qa_blocked'. It is intentionally not consumed by
    the pipeline until the operator presses Send to re-edit in the app, which
    promotes it to status='pending' through the operator API.
    """
    if not draft_name or not qa_gate.get("qa_review_required"):
        return
    defects = _qa_defects(qa_gate)
    reasons = (
        qa_gate.get("approval_blocked_reasons")
        or qa_gate.get("review_required_reasons")
        or _reasons_from_defects(defects)
    )
    payload = {
        "draft_name": draft_name,
        "notes": _qa_reedit_notes(draft_name, qa_gate),
        "status": "qa_blocked",
        "origin": "qa_gate",
        "qa_defects": defects,
        "approval_blocked_reasons": [str(item) for item in reasons if str(item).strip()],
        "max_attempts": max_attempts,
    }
    # Athlete and output binding (pipeline.reprocess_binding). Always written - a valid binding or an explicit
    # `binding_missing` marker - so a refreshed task can never keep the binding of an earlier output revision.
    if not (binding or {}).get("target_athlete_key"):
        from pipeline.reprocess_binding import missing_marker
        binding = missing_marker(draft_name, "binding_not_supplied")
    payload["target_athlete_key"] = binding["target_athlete_key"]
    payload["original_output_sha256"] = binding.get("original_output_sha256") or None
    existing = _active_reedit_task(draft_name)
    if existing:
        if existing.get("status") == "qa_blocked":
            # Compare-and-swap: refresh only while the task is still qa_blocked (not promoted meanwhile).
            (_supabase().table("reprocess_requests").update(payload)
             .eq("id", existing["id"]).eq("status", "qa_blocked").execute())
        return
    try:
        _supabase().table("reprocess_requests").insert(payload).execute()
    except Exception as exc:
        # reprocess_requests_active_qa_block_idx allows one active task per draft: a concurrent writer won.
        # Refresh that task under the same compare-and-swap instead of failing or duplicating it.
        if "duplicate" not in str(exc).lower() and "23505" not in str(exc):
            raise
        existing = _active_reedit_task(draft_name)
        if existing and existing.get("status") == "qa_blocked":
            (_supabase().table("reprocess_requests").update(payload)
             .eq("id", existing["id"]).eq("status", "qa_blocked").execute())


def supersede_unsent_qa_tasks(draft_name: str) -> None:
    """Withdraw the QA task of an earlier render once a new render of the same draft passed.

    The task describes bytes that no longer exist, yet it would keep the passing reel blocked. Only a task the gate
    opened and nobody sent to re-edit is withdrawn; an operator's own request always stays.
    """
    from pipeline.repair_lifecycle import check_transition
    if not str(draft_name or "").strip():
        return
    check_transition("qa_blocked", "cancelled")
    from datetime import datetime, timezone
    (_supabase().table("reprocess_requests")
     .update({"status": "cancelled", "processed_at": datetime.now(timezone.utc).isoformat()})
     .eq("draft_name", draft_name).eq("status", "qa_blocked").eq("origin", "qa_gate").execute())


def fetch_recent_draft_feedback(limit: int = 500) -> list[dict]:
    """Structured operator feedback rows (draft_feedback table), most recent first.

    Consumed by pipeline/stages/feedback.py to fold negative labels (BORING,
    CUT_TOO_EARLY, WRONG_ATHLETE, etc.) into the existing prompt-injection
    learning loop, and by the missed-good-moment recall report.
    """
    res = (_supabase().table("draft_feedback").select("*")
           .order("created_at", desc=True).limit(limit).execute())
    return res.data or []


def fetch_pending_reprocess() -> list[dict]:
    """Operator reprocess requests not yet acted on."""
    res = (_supabase().table("reprocess_requests").select("*")
           .eq("status", "pending").order("created_at").execute())
    return res.data or []


def mark_reprocess(req_id: str, status: str) -> None:
    from datetime import datetime, timezone
    _supabase().table("reprocess_requests").update({
        "status":       status,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", req_id).execute()


REPROCESS_DONE = "done"
REPROCESS_UNVERIFIED = "reprocessed_unverified"
REPROCESS_CLOSE_NOT_APPLIED = "close_not_applied"
REPROCESS_CLOSE_FAILED = "close_failed"
REPROCESS_CLOSE_SKIPPED = "close_skipped_no_run_id"


def claim_reprocess(req_id: str, run_id: str | None = None) -> bool:
    """Move one request from 'pending' to 'queued' for this run, atomically.

    The update matches only while the row is still 'pending', so of two workers that fetched the same request
    exactly one claims it; the other gets no row back and must not process it. The claiming run is recorded in
    last_pipeline_run_id so only that run can close the request.
    """
    from datetime import datetime, timezone

    if not req_id or not run_id:
        # Without a run id the claim could never be tied to this run, so no run could later close it safely.
        logger.warning("reprocess request %s not claimed: no PIPELINE_RUN_ID", req_id)
        return False
    from pipeline.repair_lifecycle import check_transition
    check_transition("pending", "queued")
    payload: dict = {"status": "queued", "processed_at": datetime.now(timezone.utc).isoformat(),
                     "last_pipeline_run_id": run_id}
    try:
        res = (_supabase().table("reprocess_requests").update(payload)
               .eq("id", req_id).eq("status", "pending").execute())
    except Exception as exc:
        logger.warning("reprocess request %s not claimed: %s", req_id, exc)
        return False
    rows = getattr(res, "data", None) or []
    return any(isinstance(r, dict) and str(r.get("id")) == str(req_id)
               and str(r.get("last_pipeline_run_id")) == str(run_id) for r in rows)


def close_reprocess_requests(outcomes: dict[str, Any], run_id: str | None = None) -> dict[str, str]:
    """Close exactly the reprocess requests this run claimed, each by its own result.

    `outcomes` maps a request id to its repair verdict (`pipeline.reprocess_binding.judge`: a dict with
    `verified`, `repair_output_sha256`, ...) or, for older callers, to a bare bool. A request whose re-edit did
    not pass is `reprocessed_unverified`, never `done`. With a verdict, the same update records the repair
    evidence: `repair_attempt_id` (this run), `repair_output_sha256` and `repair_verdict`.

    A request is reported closed only when the update returned that very row, still owned by `run_id`. An update
    that matched no row (already closed, claimed by another run, wrong id) is `close_not_applied`; a write error
    is `close_failed`; without a run id nothing is written (`close_skipped_no_run_id`), because ownership could
    not be checked.
    """
    from datetime import datetime, timezone

    written: dict[str, str] = {}
    for req_id, outcome in (outcomes or {}).items():
        if not req_id:
            continue
        if not run_id:
            logger.warning("reprocess request %s not closed: no PIPELINE_RUN_ID", req_id)
            written[req_id] = REPROCESS_CLOSE_SKIPPED
            continue
        verdict = outcome if isinstance(outcome, dict) else None
        verified = (verdict.get("verified") if verdict is not None else outcome) is True
        status = REPROCESS_DONE if verified else REPROCESS_UNVERIFIED
        from pipeline.repair_lifecycle import check_transition
        check_transition("queued", status)
        payload: dict[str, Any] = {"status": status, "processed_at": datetime.now(timezone.utc).isoformat()}
        if verdict is not None:
            payload["repair_attempt_id"] = run_id
            payload["repair_output_sha256"] = verdict.get("repair_output_sha256") or None
            payload["repair_verdict"] = verdict
        query = (_supabase().table("reprocess_requests").update(payload)
                 .eq("id", req_id).eq("status", "queued").eq("last_pipeline_run_id", run_id))
        try:
            res = query.execute()
        except Exception as exc:  # one failed write must not close or skip the others
            logger.warning("reprocess request %s not closed: %s", req_id, exc)
            written[req_id] = REPROCESS_CLOSE_FAILED
            continue
        rows = getattr(res, "data", None) or []
        applied = any(isinstance(r, dict) and str(r.get("id")) == str(req_id)
                      and str(r.get("last_pipeline_run_id")) == str(run_id)
                      and r.get("status") == status for r in rows)
        if not applied:
            logger.warning("reprocess request %s not closed: no row of this run matched", req_id)
        written[req_id] = status if applied else REPROCESS_CLOSE_NOT_APPLIED
    return written


REPROCESS_STALE_LEASE_HOURS = 6
_TERMINAL_RUN_STATUSES = {"succeeded", "failed", "no_input", "no_reviewable_drafts", "dispatch_failed", "cancelled"}


def recover_stale_reprocess(current_run_id: str | None, *, now=None) -> dict[str, str]:
    """Return requests a crashed or finished run left `queued` to a durable state; report each by id.

    A request stays `queued` when its claiming run died after the claim (before or after rendering) or failed
    to write its closure. It is recovered only when that run is provably over: its pipeline_runs row is
    terminal, absent, or silent for longer than the lease. Under compare-and-swap on (id, queued, owner):
    back to `pending` while attempts remain (counted here), else `failed_max_attempts`. The reason and the old
    owner are recorded in repair_verdict. Requests of a live run, and of this run, are not touched.
    """
    from datetime import datetime, timedelta, timezone

    now = now or datetime.now(timezone.utc)
    report: dict[str, str] = {}
    try:
        rows = (_supabase().table("reprocess_requests")
                .select("id,status,attempt_count,max_attempts,last_pipeline_run_id")
                .eq("status", "queued").execute().data or [])
    except Exception as exc:
        logger.warning("stale reprocess recovery skipped: %s", exc)
        return report
    for row in rows:
        req_id, owner = row.get("id"), row.get("last_pipeline_run_id")
        if not req_id or (current_run_id and str(owner) == str(current_run_id)):
            continue
        run = None
        if owner:
            try:
                found = (_supabase().table("pipeline_runs").select("id,status,updated_at")
                         .eq("id", owner).limit(1).execute().data or [])
                run = found[0] if found else None
            except Exception as exc:
                logger.warning("stale reprocess %s: owner run lookup failed: %s", req_id, exc)
                report[str(req_id)] = "owner_unknown_skipped"
                continue
        status = str((run or {}).get("status") or "")
        updated = (run or {}).get("updated_at")
        try:
            silent = bool(updated) and now - datetime.fromisoformat(str(updated).replace("Z", "+00:00")) > timedelta(
                hours=REPROCESS_STALE_LEASE_HOURS)
        except ValueError:
            silent = False
        if run is not None and status not in _TERMINAL_RUN_STATUSES and not silent:
            report[str(req_id)] = "owner_still_running"
            continue
        attempts = int(row.get("attempt_count") or 0)
        limit = int(row.get("max_attempts") or 3)
        target = "pending" if attempts < limit else "failed_max_attempts"
        from pipeline.repair_lifecycle import check_transition
        check_transition("queued", target)
        payload = {
            "status": target,
            "processed_at": now.isoformat(),
            "repair_verdict": {"verified": False, "reason": "claiming_run_ended_without_closure",
                               "previous_run_id": owner, "previous_run_status": status or None,
                               "previous_run_silent": silent, "recovered_by_run_id": current_run_id,
                               "checked_at": now.isoformat()},
        }
        if target == "pending":
            payload["attempt_count"] = attempts + 1
        query = (_supabase().table("reprocess_requests").update(payload)
                 .eq("id", req_id).eq("status", "queued"))
        query = query.eq("last_pipeline_run_id", owner) if owner else query
        try:
            res = query.execute()
        except Exception as exc:
            logger.warning("stale reprocess %s not recovered: %s", req_id, exc)
            report[str(req_id)] = REPROCESS_CLOSE_FAILED
            continue
        applied = any(isinstance(r, dict) and str(r.get("id")) == str(req_id) and r.get("status") == target
                      for r in (getattr(res, "data", None) or []))
        report[str(req_id)] = target if applied else REPROCESS_CLOSE_NOT_APPLIED
    return report


def close_queued_reprocess(request_ids: list[str] | None = None) -> None:
    """Kept for callers of the old name. Without ids it does nothing: a global close is never correct."""
    if not request_ids:
        logger.warning("close_queued_reprocess called without request ids: nothing closed")
        return
    close_reprocess_requests({req_id: False for req_id in request_ids})


def write_pipeline_status(stage: str, progress: float, **meta) -> None:
    """Upsert pipeline_status table (id=1). Called from orchestrator to show progress in app."""
    try:
        _supabase().table("pipeline_status").upsert({
            "id": 1,
            "stage": stage,
            "progress": round(progress, 4),
            "meta": meta,
        }).execute()
    except Exception:
        logger.warning("Failed to write pipeline status (non-critical)")
