#!/usr/bin/env python3
"""Contract for uploading large drone videos from the browser: in parts, resumable, and never started unasked."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPERATOR = ROOT / "mobile/src/features/operator/lib"
screen = (ROOT / "mobile/src/app/(operator)/pipeline.tsx").read_text(encoding="utf-8")
client = (OPERATOR / "multipartUploadClient.ts").read_text(encoding="utf-8")
ledger = (OPERATOR / "multipartUploadLedger.ts").read_text(encoding="utf-8")


def require(source: str, tokens: list[str], label: str) -> None:
    missing = [token for token in tokens if token not in source]
    if missing:
        raise SystemExit(f"{label} missing: {missing}")


require(screen, [
    "uploadLargeFile({", "LARGE_UPLOAD_CONCURRENCY_LIMIT = 2", "registerBrowserSourceFile",
    "selectionToContinue(", "pipeline-upload-keep-open", "await uploadSelectedItems(", "Retry",
], "upload screen")
require(client, [
    "findDurableMultipartUpload", "reconcileWithServer", "completed_parts", "browserSourceReader.readRange",
    "MAX_PART_ATTEMPTS = 6", "'/api/operator/upload/multipart/part-url'", "'/api/operator/upload/multipart/record-part'",
    "'/api/operator/upload/multipart/complete'", "'/api/operator/upload/multipart/cleanup'",
    "withTransferSlot(", "putPart(", "waitForConnection", "removeDurableMultipartUpload",
], "resumable multipart client")
require((OPERATOR / "partTransfer.ts").read_text(encoding="utf-8"), ["PARALLEL_PARTS = 6", "getResponseHeader('etag')", "STALL_MS"], "parallel parts")
require((OPERATOR / "uploadStore.ts").read_text(encoding="utf-8"), ["beforeunload", "wakeLock"], "upload that outlives its screen")
require(ledger, [
    "sportreel:multipart-upload-ledger:v1", "uploadId: string", "completedParts: DurableMultipartPart[]",
    "AsyncStorage.setItem", "serializeMutation",
], "durable multipart ledger")
print("Browser large-video upload contract checks passed")
