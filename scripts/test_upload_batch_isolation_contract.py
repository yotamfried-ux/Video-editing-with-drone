#!/usr/bin/env python3
"""CI/test uploads must never attach to an existing production-ready batch.

Layers: (1) the operator app never adopts a restored ready batch as an upload target,
(2) the database seals ready/failed/running/completed/cancelled batches against new
source rows and reservations. The Postgres behavioural proof lives in
database/tests/upload_batch_removed_sources.sql (run by the upload-batch DB workflow).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_app_never_adopts_restored_ready_batch_as_upload_target() -> None:
    src = read("mobile/src/app/(operator)/pipeline.tsx")
    block = src[src.index("const restoreReadyServerBatch"):src.index("useEffect(() => {\n    void restoreReadyServerBatch()")]
    assert "setRestoredServerBatch({" in block
    assert "setActiveBatchId(batches[0]" not in block, "restored ready batch must not become the upload target"


def test_database_seals_non_collecting_batches() -> None:
    sql = read("database/migrations/20261006_seal_ready_upload_batches.sql")
    for token in (
        "before insert on public.source_uploads",
        "v_state not in ('collecting', 'uploading')",
        "if v_batch.state in ('ready', 'failed', 'running', 'completed', 'cancelled')",
        "it is sealed",
    ):
        assert token in sql, token


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn(); print(f"ok  {fn.__name__}")
    print(f"{len(tests)} upload batch isolation checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
