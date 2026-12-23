#!/usr/bin/env python3
"""scripts/setup_cloud_release.sh against a fake gcloud: a look changes nothing, --apply creates what is missing, a
second --apply changes nothing, and a provider with another condition stops the script."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
P = os.environ["FAKE_STATE"]; st = json.load(open(P)); a = [x for x in sys.argv[1:] if x != "--quiet"]
opt = {x.split("=", 1)[0]: x.split("=", 1)[1] for x in a if x.startswith("--") and "=" in x}
w = [x for x in a if not x.startswith("--")]; cmd = " ".join(w)
def save(): json.dump(st, open(P, "w"))
def change(): st["changes"].append(" ".join(a)); save(); sys.exit(0)
if "add-iam-policy-binding" in w:
    k = " ".join(x for x in w if x != "add-iam-policy-binding")
    st["iam"].setdefault(k, []).append([opt["--role"], opt["--member"]]); change()
if "get-iam-policy" in w:
    k = " ".join(x for x in w if x != "get-iam-policy")
    print(json.dumps({"bindings": [{"role": r, "members": [m]} for r, m in st["iam"].get(k, [])]})); sys.exit(0)
if cmd.startswith("projects describe"): print("42")
elif cmd == "services list": print("\n".join(st["apis"]))
elif cmd.startswith("services enable"): st["apis"].append(w[2]); change()
elif "create" in w or "create-oidc" in w:
    if "create-oidc" in w: st["condition"] = opt["--attribute-condition"]
    st["things"].append(w[w.index("create" if "create" in w else "create-oidc") + 1]); change()
elif "providers describe" in cmd:
    if st["condition"] is None: sys.exit(1)
    print(st["condition"])
elif cmd.startswith(("iam workload-identity-pools describe", "iam service-accounts describe")):
    sys.exit(0 if w[-1].split("@")[0] in st["things"] else 1)
elif cmd.startswith("run jobs update"):
    for f in ("--update-env-vars", "--update-secrets"):
        if f in opt: st["job_env"].append(opt[f].split("=", 1)[0])
    change()
elif cmd.startswith("run services describe") or cmd.startswith("run jobs describe"):
    web = "services" in w
    env = ([{"name": "OPERATOR_SECRET", "valueFrom": {"secretKeyRef": {"name": "operator", "key": "latest"}}},
            {"name": "FIREBASE_PROJECT_ID", "value": "fb-project"}] if web else [{"name": n} for n in st["job_env"]])
    f = opt["--format"]
    if f == "json": print(json.dumps({"spec": {"template": {"spec": {"containers": [{"env": env}]}}}}))
    elif "url" in f: print("https://web.example")
    else: print("web@p.iam.gserviceaccount.com" if web else "job@p.iam.gserviceaccount.com")
else: sys.exit("unexpected: " + cmd)
'''


def main() -> int:
    failures = []

    def check(condition: bool, what: str) -> None:
        print(("PASS " if condition else "FAIL ") + what)
        if not condition:
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "gcloud").write_text(FAKE)
        (Path(tmp) / "gcloud").chmod(0o755)
        (Path(tmp) / "sleep").write_text("#!/bin/sh\n")
        (Path(tmp) / "sleep").chmod(0o755)
        state = Path(tmp) / "state.json"
        env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "FAKE_STATE": str(state)}

        def reset(**extra):
            state.write_text(json.dumps({"iam": {}, "apis": ["run.googleapis.com"], "things": [], "condition": None,
                                         "job_env": [], "changes": [], **extra}))

        def run(*args):
            before = len(json.loads(state.read_text())["changes"])
            r = subprocess.run(["bash", str(ROOT / "scripts/setup_cloud_release.sh"), *args], env=env, capture_output=True, text=True)
            return r, json.loads(state.read_text())["changes"][before:]

        reset()
        r, changes = run()
        check(r.returncode == 0 and changes == [] and "item(s) missing" in r.stdout, f"without --apply nothing changes {r.stderr[-300:]}")
        r, changes = run("--apply")
        done = "\n".join(changes)
        check(r.returncode == 0, f"--apply succeeds {r.stderr[-300:]}")
        check("refs/heads/main" in done and "roles/cloudsql.client" in done and "delivery-notify" in done
              and "OPERATOR_SECRET=operator:latest" in done, "provider, permissions and job settings are created")
        check("keys create" not in done and "delete" not in done and "run deploy" not in done, "no key, no deletion, no release")
        check("roles/owner" not in done and "roles/editor" not in done, "no broad role")
        check("projects/42/locations/global/workloadIdentityPools/github/providers/video-editing" in r.stdout
              and ["EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN", "fb-project.firebaseapp.com"] in [line.split() for line in r.stdout.splitlines()] and "no RESEND_API_KEY" in r.stdout, "the values for GitHub are shown")
        r, changes = run("--apply")
        check(r.returncode == 0 and changes == [], f"a second --apply changes nothing {changes[:3]}")
        reset(condition="true", things=["github"])
        r, changes = run("--apply")
        check(r.returncode != 0 and not any("provider" in c or "iam-policy" in c for c in changes), "a provider with another condition stops it")
    print(f"{len(failures)} failing")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
