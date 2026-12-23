#!/usr/bin/env python3
"""Behaviour of the Cloud Run deployment verifier against recorded `gcloud run` shapes; no network."""
import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify_deploy", ROOT / "scripts/verify_production_deployment.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
HEAD = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def run(*, percent=100, label=HEAD, ready="True", env=("DATABASE_URL", "OPERATOR_SECRET"), domain="app.example.com",
        mapped="web"):
    service = {"metadata": {"name": "web", "annotations": {"run.googleapis.com/urls": '["https://web-1.run.app"]'}},
               "status": {"url": "https://web-x.run.app", "traffic": [{"revisionName": "web-2", "percent": percent},
                                                                      {"revisionName": "web-1", "percent": 100 - percent, "tag": "old"}]}}
    revision = {"metadata": {"labels": {"commit-sha": label}},
                "status": {"conditions": [{"type": "Ready", "status": ready}]},
                "spec": {"containers": [{"image": "img@sha256:1", "env": [{"name": n, "value": "SECRET"} for n in env]}]}}
    mappings = [{"metadata": {"name": "app.example.com"}, "spec": {"routeName": mapped}}]
    module.gcloud = lambda *a: mappings if "domain-mappings" in a else revision if "revisions" in a else service
    with tempfile.TemporaryDirectory() as folder:
        evidence = Path(folder) / "e.json"
        os.environ.update(CLOUD_RUN_SERVICE="web", GCP_PROJECT="p", GCP_REGION="r", PRODUCTION_DOMAIN=domain,
                          EXPECTED_MINIMUM_COMMIT=HEAD, REQUIRED_ENV_NAMES="DATABASE_URL,OPERATOR_SECRET",
                          DEPLOYMENT_EVIDENCE_PATH=str(evidence))
        code = module.main()
        text = evidence.read_text()
        assert "SECRET\"" not in text.replace("OPERATOR_SECRET\"", ""), "a value reached the evidence"
        return code, json.loads(text)


os.chdir(ROOT)
assert run()[0] == 0
assert run(domain="https://web-1.run.app")[0] == 0
assert run(env=("CLOUD_SQL_DATABASE_URL", "OPERATOR_SECRET"))[0] == 0
for label, kwargs in {"split traffic": {"percent": 50}, "no commit": {"label": ""}, "not ready": {"ready": "False"},
                      "missing env": {"env": ("DATABASE_URL",)}, "other service's domain": {"mapped": "studio"},
                      "unknown domain": {"domain": "evil.example.com"}, "unknown commit": {"label": "0" * 40}}.items():
    code, evidence = run(**kwargs)
    assert code == 1 and evidence["result"] == "failure", label
print("PASS: the Cloud Run deployment verifier accepts only a single ready revision of the right commit and domain")
