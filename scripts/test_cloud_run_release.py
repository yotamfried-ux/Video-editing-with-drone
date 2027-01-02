#!/usr/bin/env python3
"""Runs scripts/release/cloud_run.sh against fake gcloud, gh and curl: releases, refusals and rollbacks."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
IMAGE = "us-docker.pkg.dev/p/r/web@sha256:" + "b" * 64
FAKE = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
state = pathlib.Path(os.environ["FAKE_STATE"]); s = json.loads(state.read_text()); a = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).name
opt = {x.split("=", 1)[0]: x.split("=", 1)[1] for x in a if x.startswith("--") and "=" in x}
def save(): state.write_text(json.dumps(s))
if name == "gh": print(s["main"]); sys.exit()
if name == "curl":
    if s["live"] in s["broken"]: sys.exit(22)
    print(json.dumps({"status": "ok", "db": "ok", "releaseSha": s["sha"].get(s["live"])})); sys.exit()
if name == "python3":
    s["log"].append("check " + a[1]); save(); sys.exit(1 if s["candidate_fails"] else 0)
s["log"].append(" ".join(a[:3])); save()
if a[:3] == ["run", "jobs", "describe"]: print(s["job"])
elif a[:3] == ["run", "jobs", "update"]:
    s["job"] = opt["--image"]; s["job_args"] = a; save()
elif a[:3] == ["run", "jobs", "execute"]: sys.exit(1 if s["job_fails"] else 0)
elif a[:2] == ["run", "deploy"]:
    assert "--no-traffic" in a
    if len(opt["--tag"]) + len(a[2]) > 46: sys.exit("traffic tag and service name together are too long")  # Cloud Run's limit
    s["tag"] = {"tag": opt["--tag"], "revisionName": "web-new", "url": "https://cand.run.app"}
    s["sha"]["web-new"] = opt["--labels"].split("=")[1]; s["env"] = opt["--update-env-vars"]; save()
elif a[:3] == ["run", "services", "describe"]:
    rows = [{"revisionName": s["live"], "percent": 100}] + ([s["tag"]] if s["tag"] else [])
    if s["split"]: rows[0]["percent"] = 50; rows.append({"revisionName": "x", "percent": 50})
    print(json.dumps({"status": {"traffic": rows}}))
elif a[:3] == ["run", "services", "update-traffic"]:
    if "--remove-tags" in opt: s["tag"] = None
    if "--to-revisions" in opt: s["live"] = opt["--to-revisions"].split("=")[0]
    save(); sys.exit(1 if s["lost_response"] and s["live"] == "web-new" else 0)
else: sys.exit(f"unexpected {name} {a}")
'''


def run(step: str, **changes) -> tuple[int, dict, str]:
    state = {"main": SHA, "live": "web-old", "sha": {}, "broken": [], "candidate_fails": False, "job": "old-image",
             "job_fails": False, "tag": None, "split": False, "lost_response": False, "log": [], **changes}
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for tool in ("gcloud", "gh", "curl", "python3"):
            (root / tool).write_text(FAKE.replace("/usr/bin/env python3", os.path.realpath(os.sys.executable)))
            (root / tool).chmod(0o755)
        (root / "state").write_text(json.dumps(state))
        env = {"PATH": f"{root}:{os.environ['PATH']}", "FAKE_STATE": str(root / "state"), "GITHUB_REF": "refs/heads/main",
               "GITHUB_SHA": SHA, "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_STEP_SUMMARY": str(root / "summary"), "RUNNER_TEMP": folder, "IMAGE": IMAGE, "GCP_PROJECT": "p",
               "GCP_REGION": "r", "CLOUD_RUN_SERVICE": "web", "PIPELINE_JOB": "job", "PIPELINE_TIMEOUT": "6h",
               "PUBLIC_URL": "https://web.run.app", "FIREBASE_PROJECT_ID": "f", "FIREBASE_TENANT_ID_SPORTREEL": "t",
               "RETRY_SECONDS": "0", "REF": "x", **changes.get("env_changes", {})}
        done = subprocess.run(["bash", "scripts/release/cloud_run.sh", step], cwd=ROOT, env=env, text=True, capture_output=True)
        return done.returncode, json.loads((root / "state").read_text()), done.stdout + done.stderr


code, s, out = run("web")
assert code == 0 and s["live"] == "web-new" and s["tag"] is None, out
assert "RELEASE_SHA=" + SHA in s["env"] and "projects/p/locations/r/jobs/job" in s["env"]
assert s["log"].index("check https://cand.run.app") < s["log"].index("run services update-traffic"), s["log"]

# Run 51270806394: the real names were longer than Cloud Run allows.
code, s, out = run("web", env_changes={"CLOUD_RUN_SERVICE": "video-editing-with-drone-staging", "GITHUB_RUN_ID": "51270806394",
                                       "GITHUB_RUN_ATTEMPT": "12"})
assert code == 0 and s["live"] == "web-new", out

code, s, out = run("web", candidate_fails=True)
assert code == 1 and s["live"] == "web-old" and s["tag"] is None, "a failing candidate must never get traffic"
code, s, out = run("web", broken=["web-new"])
assert code == 1 and s["live"] == "web-old" and "Restoring web-old" in out, "must go back after a failed switch"
code, s, out = run("web", lost_response=True)
assert code == 0 and s["live"] == "web-new", "an applied switch whose response was lost is a success"
code, s, out = run("web", broken=["web-new", "web-old"])
assert code == 1 and "rollback is not verified" in out
for label, change in {"superseded": {"main": "c" * 40}, "split traffic": {"split": True},
                      "other branch": {"env_changes": {"GITHUB_REF": "refs/heads/x"}},
                      "image by tag": {"env_changes": {"IMAGE": "us-docker.pkg.dev/p/r/web:latest"}}}.items():
    code, s, out = run("web", **change)
    assert code == 1 and "run deploy --no-traffic" not in " ".join(s["log"]) and "env" not in s, label

code, s, out = run("pipeline")
assert code == 0 and s["job"] == IMAGE and "--max-retries=0" in s["job_args"], out
assert "--memory=32Gi" in s["job_args"] and "--cpu=8" in s["job_args"], "the footage of a run is held in memory"
code, s, out = run("pipeline", job_fails=True)
assert code == 1 and s["job"] == "old-image", "a pipeline image that cannot start must be withdrawn"
print("PASS: releases go live only after their checks, and every failure ends on the previous version")
