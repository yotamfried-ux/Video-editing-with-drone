from pathlib import Path
import sys
import types
import uuid

from integrations import supabase_uploader


class _Result:
    data = []


class _Table:
    def __init__(self):
        self.rows = []

    def insert(self, row):
        self.rows.append(row)
        return self

    def execute(self):
        return _Result()


class _Supabase:
    def __init__(self):
        self.reels = _Table()

    def table(self, name):
        assert name == "reels"
        return self.reels


def test_approved_preview_upload_uses_video_mp4_mime(monkeypatch, tmp_path):
    preview = tmp_path / "preview.mp4"
    preview.write_bytes(b"valid-video-fixture-placeholder")
    fake = _Supabase()
    monkeypatch.setattr(supabase_uploader, "_supabase", lambda: fake)
    uploads = []
    monkeypatch.setattr(
        "integrations.r2_storage.upload_object",
        lambda path, key, content_type=None: uploads.append((key, Path(path).read_bytes(), content_type)))

    stream = types.ModuleType("integrations.cloudflare_stream")
    def unexpected_stream_upload(path):
        raise AssertionError("approved Discover preview must not upload to Cloudflare Stream")
    stream.upload_to_stream = unexpected_stream_upload
    monkeypatch.setitem(sys.modules, "integrations.cloudflare_stream", stream)

    reel_id = supabase_uploader.publish_reel_approved(
        preview_path=str(preview),
        draft_name="APP_DLV_01_2026-09-20.mp4",
        drive_file_id="approved/APP_DLV_01_2026-09-20.mp4",
        reel_meta={"sport": "unknown"},
    )

    assert reel_id
    assert len(uploads) == 1
    key, body, content_type = uploads[0]
    assert key.startswith("reels/") and key.endswith("_preview.mp4")
    assert body
    assert content_type == "video/mp4"
    assert len(fake.reels.rows) == 1
    assert fake.reels.rows[0]["stream_uid"] is None
    # The web API signs storage_path as it is, so the row must hold the exact object key.
    assert fake.reels.rows[0]["storage_path"] == key
    # Production reels.token is UUID: token_urlsafe() text would be rejected as 22P02.
    assert str(uuid.UUID(fake.reels.rows[0]["token"])) == fake.reels.rows[0]["token"]
