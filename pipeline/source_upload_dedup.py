"""Exact byte-level duplicate gate for verified R2 source uploads.

The upload API records and HEAD-verifies each new source. Immediately before any
expensive analysis, this module hashes the downloaded bytes with SHA-256, asks
Postgres to choose the newest verified upload atomically, EXCLUDES superseded raw
objects from the run (they are retained, never deleted), and returns only canonical inputs. Perceptually similar re-exports are
intentionally outside this gate.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)
_HASH_CHUNK_BYTES = 8 * 1024 * 1024


def sha256_file(path: str, *, chunk_bytes: int = _HASH_CHUNK_BYTES) -> str:
    if chunk_bytes <= 0:
        raise ValueError("chunk_bytes must be positive")
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            chunk = source.read(chunk_bytes)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _remove_local(path: str | None) -> None:
    if not path:
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("Could not remove local dedup staging file %s", path, exc_info=True)


_CGROUP_LIMITS = ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes")


def _memory_limit() -> int | None:
    """The memory of this Cloud Run job, or None elsewhere (a normal machine has a real disk)."""
    if not os.getenv("CLOUD_RUN_JOB"):
        return None
    found = []
    for path in _CGROUP_LIMITS:
        try:
            found.append(int(Path(path).read_text().strip()))
        except (OSError, ValueError):
            continue
    try:
        found.append(int(re.search(r"MemTotal:\s+(\d+) kB", Path("/proc/meminfo").read_text()).group(1)) * 1024)
    except (OSError, AttributeError):
        pass
    return min(found, default=None)


def _check_it_fits(videos: list[dict[str, Any]], limit: int | None = None) -> None:
    """Refuse, before anything is paid for, footage that this run cannot hold.

    The temporary disk of Cloud Run is memory. A run keeps its sources and its finished reels there, about as large
    again, next to 6 GB for the model and ffmpeg. Without room every render is killed after the analysis was paid for.
    """
    limit = limit or _memory_limit()
    total = sum(int(video.get("size") or 0) for video in videos)
    if limit and total > max(0, (limit - 6 * 1024 ** 3) // 2):
        raise RuntimeError(
            f"{len(videos)} videos of {total / 1e9:.1f} GB are too much for one run, which holds up to "
            f"{max(0, (limit - 6 * 1024 ** 3) // 2) / 1e9:.1f} GB. Upload and run them in smaller groups. Nothing was processed.")


def _download_workers() -> int:
    try:
        return max(1, int(os.getenv("SPORTREEL_DOWNLOAD_WORKERS", "4")))
    except ValueError:
        return 4


def _download_in_order(videos: list[dict[str, Any]], download_one: Callable[[dict[str, Any]], dict[str, Any] | None]):
    """Download up to SPORTREEL_DOWNLOAD_WORKERS sources at once, yielding results in the input order.

    The admission decisions below stay sequential and in order (the first copy of duplicate bytes is the
    canonical one); only the network transfers overlap. Run 42857524999 spent 3.5 min downloading 29 sources
    (~7 GB) one after another before analysis could start.
    """
    import time
    from concurrent.futures import ThreadPoolExecutor

    workers = min(_download_workers(), max(1, len(videos)))
    started = time.monotonic()
    if workers <= 1:
        for video in videos:
            yield download_one(video)
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="source-download") as pool:
            futures = [pool.submit(download_one, video) for video in videos]
            for future in futures:
                yield future.result()
    print(f"⏱️  download_sources took {time.monotonic() - started:.1f}s sources={len(videos)} workers={workers}")


def prepare_canonical_sources(
    videos: list[dict[str, Any]],
    download_one: Callable[[dict[str, Any]], dict[str, Any] | None],
    *,
    storage_backend: str | None = None,
    get_upload: Callable[[str], dict[str, Any] | None] | None = None,
    resolve_duplicate: Callable[[str, str], dict[str, Any]] | None = None,
    delete_source: Callable[[str], None] | None = None,  # accepted for compatibility; never called
    preserve_sources: bool = True,                         # accepted for compatibility; deletion is gone
    mark_removed: Callable[[str, str], None] | None = None,
    mark_removal_error: Callable[[str, str, str], None] | None = None,
) -> list[dict[str, Any]]:
    """Download, hash, reconcile, and return only canonical source metadata.

    Legacy raw objects without a manifest remain eligible with a warning so this
    focused change does not silently strand pre-migration footage. Tracked rows
    that are not verified are excluded per-object rather than aborting a batch;
    this prevents a stale failed upload from blocking a later verified retry.
    GAP-015 stays open until legacy backfill and a real R2 duplicate test exist.
    """
    backend = (storage_backend or os.getenv("STORAGE_BACKEND", "drive")).strip().lower()
    if backend != "r2" or not videos:
        return videos

    if any(callback is None for callback in (get_upload, resolve_duplicate, mark_removed, mark_removal_error)):
        from integrations.source_uploads import (
            get_source_upload,
            mark_source_removal_error,
            mark_source_removed,
            resolve_exact_source_duplicate,
        )

        get_upload = get_upload or get_source_upload
        resolve_duplicate = resolve_duplicate or resolve_exact_source_duplicate
        mark_removed = mark_removed or mark_source_removed
        mark_removal_error = mark_removal_error or mark_source_removal_error

    assert get_upload is not None
    assert resolve_duplicate is not None
    assert mark_removed is not None
    assert mark_removal_error is not None

    _check_it_fits(videos)
    prepared_by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    for downloaded in _download_in_order(videos, download_one):
        if downloaded is None:
            continue
        path = str(downloaded["path"])
        meta = dict(downloaded["meta"])
        key = str(meta.get("id") or meta.get("key") or "")
        if not key:
            _remove_local(path)
            raise RuntimeError("R2 source is missing its immutable storage key")
        order.append(key)

        upload = get_upload(key)
        if upload is None:
            logger.warning(
                "R2 source %s has no durable source_uploads row; allowing legacy input without exact-upload dedup",
                key,
            )
            meta["_local_path"] = path
            prepared_by_key[key] = meta
            continue

        upload_id = str(upload.get("id") or "")
        status = str(upload.get("status") or "")
        canonical_upload_id = str(upload.get("canonical_upload_id") or upload_id)

        if status == "superseded":
            # Excluded from analysis only. The original object is RETAINED: duplicates are never deleted.
            logger.info("Superseded R2 source %s excluded from this run and retained in storage", key)
            _remove_local(path)
            prepared_by_key.pop(key, None)
            continue

        if status != "verified" or not upload.get("verified_at"):
            logger.warning(
                "Skipping tracked R2 source %s because it is not durably verified (status=%s)",
                key,
                status or "missing",
            )
            _remove_local(path)
            prepared_by_key.pop(key, None)
            continue

        actual_size = Path(path).stat().st_size
        verified_size = upload.get("verified_size_bytes")
        if verified_size is not None and int(verified_size) != actual_size:
            _remove_local(path)
            raise RuntimeError(
                f"R2 source {key} changed after verification: verified={verified_size}, downloaded={actual_size}"
            )

        # Memoized: perception's sidecar key, the analysis cache key and the evidence cache hash the same file.
        from integrations import llm_cache

        content_sha256 = llm_cache.file_sha256(path)
        decision = resolve_duplicate(upload_id, content_sha256)
        canonical = decision["canonical"]
        canonical_key = str(canonical.get("storage_key") or "")
        canonical_id = str(canonical.get("upload_id") or "")
        if not canonical_key or not canonical_id:
            _remove_local(path)
            raise RuntimeError("Exact-source dedup decision is missing canonical identity")

        for superseded in decision.get("superseded", []):
            old_id = str(superseded.get("upload_id") or "")
            old_key = str(superseded.get("storage_key") or "")
            if not old_id or not old_key or old_id == canonical_id:
                continue
            old_meta = prepared_by_key.pop(old_key, None)
            _remove_local(str(old_meta.get("_local_path")) if old_meta else None)
            # Retained, not deleted: the older upload stays in storage, excluded from this run by the DB decision.
            logger.info("Superseded R2 source %s excluded from this run and retained in storage", old_key)

        if key == canonical_key:
            meta["_local_path"] = path
            meta["content_sha256"] = content_sha256
            meta["source_upload_id"] = canonical_id
            prepared_by_key[key] = meta
        else:
            _remove_local(path)
            prepared_by_key.pop(key, None)

    return [prepared_by_key[key] for key in order if key in prepared_by_key]
