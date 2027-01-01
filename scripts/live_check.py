#!/usr/bin/env python3
"""Read-only checks of a deployed SportReel web service. Standard library only; changes nothing.

    python3 scripts/live_check.py https://<host> [--expected-sha <commit>] [--evidence out.json]

With OPERATOR_SECRET in the environment it also reads the operator screens' data.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)
OPERATOR_READS = ("drafts", "athletes", "reels", "pipeline/runs", "pipeline/status", "support", "reprocess")


def fetch(url: str, *, method: str = "GET", headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    for attempt in range(3):
        request = urllib.request.Request(url, method=method, headers={"User-Agent": "sportreel-live-check", **(headers or {})})
        try:
            with OPENER.open(request, timeout=30) as response:
                return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
        except urllib.error.HTTPError as error:
            return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read()
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2)
    raise AssertionError("unreachable")


def as_json(body: bytes) -> dict:
    try:
        value = json.loads(body)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--expected-sha", default="")
    parser.add_argument("--evidence", default="")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    results: list[dict[str, object]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'} {name}{f' — {detail}' if detail else ''}", flush=True)

    status, _, body = fetch(f"{base}/api/health")
    health = as_json(body)
    check("health: service and database answer", status == 200 and health.get("db") == "ok", f"HTTP {status}")
    check("health: the server can check who is signed in", health.get("signIn") == "ok",
          f"signIn={health.get('signIn')}; needs firebaseauth.users.get, see docs/infrastructure/DEPLOY.md")
    if args.expected_sha:
        check("health: the expected commit is live", health.get("releaseSha") == args.expected_sha,
              f"releaseSha={health.get('releaseSha')}")

    status, _, body = fetch(f"{base}/api/pricing")
    prices = as_json(body).get("pricing") or []
    # Whole agorot of at least 200 (2 shekels). Smaller values mean the price migration did not run.
    bad = [row for row in prices if float(row.get("price_ils") or 0) < 200 or float(row["price_ils"]) % 1]
    check("prices: listed in agorot", status == 200 and bool(prices) and not bad,
          f"HTTP {status}, {len(prices)} sports, {len(bad)} invalid")

    status, headers, body = fetch(f"{base}/login")
    page = body.decode("utf-8", "replace")
    check("app page: served as HTML", status == 200 and "text/html" in headers.get("content-type", ""), f"HTTP {status}")
    check("app page: security headers", headers.get("x-frame-options") == "DENY"
          and headers.get("x-content-type-options") == "nosniff")
    bundles = re.findall(r'src="(/_expo/[^"]+\.js)"', page)
    check("app page: references the app bundle", bool(bundles), ", ".join(bundles))
    fonts: list[str] = []
    for bundle in bundles:
        status, headers, body = fetch(base + bundle)
        script = body.decode("utf-8", "replace")
        check("app bundle: loads", status == 200 and "javascript" in headers.get("content-type", ""),
              f"HTTP {status}, {len(body) // 1024} KB")
        check("app bundle: sign-in is configured", bool(re.search(r"AIza[0-9A-Za-z_-]{35}", script)),
              "Firebase web key present" if "AIza" in script else "no Firebase web key in the bundle")
        fonts += re.findall(r'"(/assets/[^"]+\.(?:ttf|otf|woff2?))"', script)
    fonts = sorted(set(fonts))
    wanted = [f for f in fonts if re.search(r"Ionicons|MaterialCommunity|PlusJakartaSans_(400Regular|700Bold)\.", f)]
    broken = []
    for font in wanted:
        status, headers, _ = fetch(base + font, method="HEAD")
        if status != 200 or "text/html" in headers.get("content-type", ""):
            broken.append(f"{Path(font).name} HTTP {status}")
    check("fonts and icons: load", bool(wanted) and not broken, "; ".join(broken) or f"{len(wanted)} checked")

    for doc in ("privacy", "terms"):
        status, headers, body = fetch(f"{base}/legal/{doc}")
        check(f"legal page: {doc}", status == 200 and len(body) > 2000, f"HTTP {status}")

    for path in ("/api/me/profile", "/api/operator/drafts", "/api/operator/pipeline/runs"):
        status, _, _ = fetch(base + path)
        check(f"private data without sign-in is refused: {path}", status == 401, f"HTTP {status}")
    status, _, _ = fetch(f"{base}/api/operator/drafts", headers={"x-operator-secret": "wrong-" + "0" * 32})
    check("wrong operator password is refused", status == 401, f"HTTP {status}")
    status, _, _ = fetch(f"{base}/api/me/profile", headers={"Authorization": "Bearer not-a-token"})
    check("forged sign-in token is refused", status == 401, f"HTTP {status}")

    secret = os.getenv("OPERATOR_SECRET", "").strip()
    if secret:
        for name in OPERATOR_READS:
            status, _, _ = fetch(f"{base}/api/operator/{name}", headers={"x-operator-secret": secret})
            check(f"operator screen data: {name}", status == 200, f"HTTP {status}")
    else:
        print("NOT TESTED operator screen data (OPERATOR_SECRET is not set)")

    failed = [row for row in results if not row["ok"]]
    if args.evidence:
        Path(args.evidence).write_text(json.dumps({
            "url": base, "expected_sha": args.expected_sha or None, "checks": results,
            "operator_data_tested": bool(secret), "result": "failure" if failed else "success",
        }, indent=2), encoding="utf-8")
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed for {base}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
