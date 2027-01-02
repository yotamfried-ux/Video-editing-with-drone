#!/usr/bin/env python3
"""Make the light review copy of every draft that has none. Adds files only; drafts are read, never changed."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from integrations import r2_storage, review_copy  # noqa: E402


def main() -> int:
    copies = {o["Key"] for o in r2_storage.list_objects("previews/review/")}
    drafts = [o for o in r2_storage.list_objects(r2_storage.REVIEW_PREFIX) if o["Key"].lower().endswith(".mp4")]
    failed = 0
    for draft in drafts:
        name = draft["Key"].rsplit("/", 1)[-1]
        if review_copy.key_for(name, draft["Size"]) in copies:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            path = r2_storage.download_object(draft["Key"], str(Path(tmp) / "draft.mp4"))
            key = review_copy.publish(path, name)
        if key:
            size = r2_storage._head(key)["ContentLength"]
            print(f"copied {name}: {draft['Size'] / 1e6:.0f} MB -> {size / 1e6:.1f} MB")
        else:
            failed += 1
            print(f"FAILED {name}")
    print(f"{len(drafts)} draft(s), {failed} without a copy")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
