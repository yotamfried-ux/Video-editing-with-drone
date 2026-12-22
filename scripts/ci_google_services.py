#!/usr/bin/env python3
"""Give an Android CI build the Firebase client file the project deliberately does not commit.

mobile/google-services.json is git-ignored, and `expo prebuild` stops without it, so every Android build on a fresh
checkout failed before compiling anything. CI builds only compile and drive the app; they send no push notifications.
A placeholder with the app's own package name is therefore enough. A file that already exists is never touched, and
store builds (EAS) must keep using the real one.
"""
from __future__ import annotations

import json
from pathlib import Path

MOBILE = Path(__file__).resolve().parents[1] / "mobile"


def placeholder(package_name: str) -> dict:
    return {
        "project_info": {"project_number": "000000000000", "project_id": "ci-placeholder"},
        "client": [{
            "client_info": {"mobilesdk_app_id": "1:000000000000:android:0000000000000000",
                            "android_client_info": {"package_name": package_name}},
            "oauth_client": [],
            "api_key": [{"current_key": "ci-placeholder"}],
            "services": {"appinvite_service": {"other_platform_oauth_client": []}},
        }],
        "configuration_version": "1",
    }


def main() -> int:
    android = json.loads((MOBILE / "app.json").read_text(encoding="utf-8"))["expo"]["android"]
    target = MOBILE / android["googleServicesFile"]
    if target.exists():
        print(f"{target.name} exists; left as it is")
        return 0
    target.write_text(json.dumps(placeholder(android["package"]), indent=2) + "\n", encoding="utf-8")
    print(f"wrote a placeholder {target.name} for {android['package']} (push notifications are off in this build)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
