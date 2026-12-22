#!/usr/bin/env python3
"""Authoritative backend fixture/evidence for the Android user-journey E2E.

Creates two verified users in the SportReel Identity Platform tenant with CI's Google credentials, then checks what
the app wrote directly in the database. Cross-user isolation is checked through the web API with real ID tokens,
because the app has no other way to reach data.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DB_BASE = os.environ.get("DB_REST_URL", "").rstrip("/")
DB_KEY = os.environ.get("DB_REST_KEY", "")
API_BASE = os.environ.get("EXPO_PUBLIC_API_BASE_URL", "").rstrip("/")
IDENTITY_BASE = os.environ.get("IDENTITY_TOOLKIT_URL", "https://identitytoolkit.googleapis.com").rstrip("/")
STATE = Path(os.environ.get("E2E_STATE_PATH", "/tmp/sportreel-user-e2e.json"))


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def request(method: str, url: str, *, token: str = "", body: object | None = None,
            extra: dict[str, str] | None = None) -> tuple[int, object | None]:
    headers = {"Content-Type": "application/json", **(extra or {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = raw
        return exc.code, payload


def service_rows(table: str, query: str) -> list[dict]:
    status, payload = request("GET", f"{DB_BASE}/rest/v1/{table}?{query}", token=DB_KEY)
    if status != 200 or not isinstance(payload, list):
        raise RuntimeError(f"{table} query failed ({status}): {payload}")
    return payload


def service_delete(table: str, query: str) -> None:
    status, payload = request("DELETE", f"{DB_BASE}/rest/v1/{table}?{query}", token=DB_KEY,
                              extra={"Prefer": "return=minimal"})
    if status not in (200, 204):
        raise RuntimeError(f"{table} cleanup failed ({status}): {payload}")


def admin_token() -> str:
    return os.environ.get("GCP_ACCESS_TOKEN", "").strip() or subprocess.run(
        ["gcloud", "auth", "print-access-token"], check=True, capture_output=True, text=True).stdout.strip()


def tenant_url(action: str = "") -> str:
    project, tenant = required("FIREBASE_PROJECT_ID"), required("FIREBASE_TENANT_ID_SPORTREEL")
    return f"{IDENTITY_BASE}/v1/projects/{project}/tenants/{tenant}/accounts{action}"


def create_user(email: str, password: str) -> str:
    status, payload = request("POST", tenant_url(), token=admin_token(),
                              extra={"x-goog-user-project": required("FIREBASE_PROJECT_ID")},
                              body={"email": email, "password": password, "emailVerified": True})
    if status != 200 or not isinstance(payload, dict) or not payload.get("localId"):
        raise RuntimeError(f"create test user failed ({status}): {payload}")
    return str(payload["localId"])


def delete_user(firebase_uid: str) -> None:
    status, payload = request("POST", tenant_url(":delete"), token=admin_token(),
                              extra={"x-goog-user-project": required("FIREBASE_PROJECT_ID")},
                              body={"localId": firebase_uid})
    if status != 200:
        raise RuntimeError(f"delete test user failed ({status}): {payload}")


def sign_in(email: str, password: str) -> str:
    key = urllib.parse.quote(required("EXPO_PUBLIC_FIREBASE_API_KEY"))
    status, payload = request(
        "POST", f"{IDENTITY_BASE}/v1/accounts:signInWithPassword?key={key}",
        body={"email": email, "password": password, "tenantId": required("FIREBASE_TENANT_ID_SPORTREEL"),
              "returnSecureToken": True},
    )
    if status != 200 or not isinstance(payload, dict) or not payload.get("idToken"):
        raise RuntimeError(f"test-user sign in failed ({status}): {payload}")
    return str(payload["idToken"])


def profile(token: str) -> dict | None:
    status, payload = request("GET", f"{API_BASE}/api/me/profile", token=token)
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"profile request failed ({status}): {payload}")
    return payload.get("data")


def app_user_id(firebase_uid: str, token: str) -> str:
    profile(token)  # the first authenticated request links the sign-in to an application user
    rows = service_rows("app_users", urllib.parse.urlencode({"firebase_uid": f"eq.{firebase_uid}", "select": "id"}))
    if len(rows) != 1:
        raise RuntimeError(f"expected one application user for the test sign-in, found {len(rows)}")
    return str(rows[0]["id"])


def seed(args: argparse.Namespace) -> None:
    state: dict[str, str] = {"marker": args.marker}
    for role, email, password in (("primary", args.email, args.password),
                                  ("secondary", args.other_email, args.other_password)):
        state[f"{role}_uid"] = create_user(email, password)
        STATE.write_text(json.dumps(state))  # after every step, so a failed seed can still be cleaned up
        token = sign_in(email, password)
        state[f"{role}_id"] = app_user_id(state[f"{role}_uid"], token)
        STATE.write_text(json.dumps(state))
    # The primary user keeps no name, so the real post-login name screen is exercised by the journey.
    status, payload = request("PUT", f"{API_BASE}/api/me/profile", token=token,
                              body={"name": f"E2E Other {args.marker}"})
    if status != 200:
        raise RuntimeError(f"secondary profile was not saved ({status}): {payload}")
    print("PASS seeded two isolated verified test users")


def verify(args: argparse.Namespace) -> None:
    state = json.loads(STATE.read_text())
    marker = state["marker"]
    primary = state["primary_id"]
    expected_name = f"E2E Android {marker}"
    support_send = f"support-send-{marker}"
    support_cancel = f"support-cancel-{marker}"
    suggestion_send = f"suggestion-send-{marker}"
    suggestion_cancel = f"suggestion-cancel-{marker}"

    qp = urllib.parse.urlencode({"user_id": f"eq.{primary}", "select": "user_id,name,email"})
    profiles = service_rows("athlete_profiles", qp)
    if len(profiles) != 1 or profiles[0].get("name") != expected_name:
        raise RuntimeError(f"profile evidence mismatch: {profiles}")

    def by_message(table: str, message: str) -> list[dict]:
        q = urllib.parse.urlencode({
            "user_id": f"eq.{primary}",
            "message": f"eq.{message}",
            "select": "id,user_id,message",
        })
        return service_rows(table, q)

    if len(by_message("support_tickets", support_send)) != 1:
        raise RuntimeError("support Send Message did not create exactly one row")
    if by_message("support_tickets", support_cancel):
        raise RuntimeError("support Cancel unexpectedly created a row")
    if len(by_message("suggestions", suggestion_send)) != 1:
        raise RuntimeError("Send Suggestion did not create exactly one row")
    if by_message("suggestions", suggestion_cancel):
        raise RuntimeError("suggestion Cancel unexpectedly created a row")

    own = profile(sign_in(os.environ["E2E_EMAIL"], os.environ["E2E_PASSWORD"]))
    if not own or own.get("user_id") != primary or own.get("name") != expected_name:
        raise RuntimeError("primary user cannot read their own profile through the API")

    other_token = sign_in(os.environ["E2E_OTHER_EMAIL"], os.environ["E2E_OTHER_PASSWORD"])
    # The API must take the user from the token only: naming someone else in the request changes nothing.
    leaked = request("GET", f"{API_BASE}/api/me/profile?user_id={primary}", token=other_token)[1]
    if not isinstance(leaked, dict) or (leaked.get("data") or {}).get("user_id") != state["secondary_id"]:
        raise RuntimeError("isolation leak: the second user did not get their own profile")
    status, payload = request("PUT", f"{API_BASE}/api/me/profile", token=other_token,
                              body={"name": f"E2E Other {marker}", "user_id": primary})
    if status != 200 or service_rows("athlete_profiles", qp)[0].get("name") != expected_name:
        raise RuntimeError(f"isolation leak: the second user changed the primary profile ({status}): {payload}")
    if request("GET", f"{API_BASE}/api/me/profile")[0] != 401:
        raise RuntimeError("an unauthenticated profile request was not rejected")

    print("PASS Android user journey backend evidence + cross-user isolation")


def cleanup(_: argparse.Namespace) -> None:
    if not STATE.exists():
        print("INFO no E2E state file; nothing to clean")
        return
    state = json.loads(STATE.read_text())
    for role in ("primary", "secondary"):
        user_id, firebase_uid = state.get(f"{role}_id"), state.get(f"{role}_uid")
        if user_id:
            owned = urllib.parse.urlencode({"user_id": f"eq.{user_id}"})
            for table, query in (("support_tickets", owned), ("suggestions", owned), ("push_tokens", owned),
                                 ("athlete_profiles", owned), ("app_users", urllib.parse.urlencode({"id": f"eq.{user_id}"}))):
                try:
                    service_delete(table, query)
                except Exception as exc:
                    print(f"WARN cleanup {table}: {exc}")
        if firebase_uid:
            try:
                delete_user(firebase_uid)
            except Exception as exc:
                print(f"WARN cleanup auth user: {exc}")
    STATE.unlink(missing_ok=True)
    print("PASS cleaned Android E2E test users/data")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seed")
    for name in ("marker", "email", "password", "other_email", "other_password"):
        s.add_argument(f"--{name.replace('_', '-')}", required=True)
    sub.add_parser("verify")
    sub.add_parser("cleanup")
    return p


def main() -> int:
    args = parser().parse_args()
    {"seed": seed, "verify": verify, "cleanup": cleanup}[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
