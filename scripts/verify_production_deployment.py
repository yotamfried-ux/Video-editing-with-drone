#!/usr/bin/env python3
"""Fail-closed verification of the live Cloud Run service: revision, commit, URL and configuration names.

Reads the service through an authenticated gcloud. Only the names of environment variables are read into the
evidence, never their values.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def gcloud(*args: str) -> Any:
    completed = subprocess.run(["gcloud", *args, "--format=json"], check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def git_contains(minimum: str, deployed: str) -> bool:
    for commit in (minimum, deployed):
        subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], check=True)
    return subprocess.run(
        ["git", "merge-base", "--is-ancestor", minimum, deployed],
        check=False,
    ).returncode == 0


def serving_revision(service: dict[str, Any]) -> str:
    live = [row for row in service.get("status", {}).get("traffic", []) if int(row.get("percent") or 0) > 0]
    if len(live) != 1 or int(live[0]["percent"]) != 100 or not live[0].get("revisionName"):
        raise RuntimeError("Expected exactly one Cloud Run revision serving 100% of traffic")
    return str(live[0]["revisionName"])


def service_hosts(service: dict[str, Any], mapped: list[dict[str, Any]]) -> set[str]:
    urls = [service.get("status", {}).get("url", "")]
    urls += json.loads(service.get("metadata", {}).get("annotations", {}).get("run.googleapis.com/urls", "[]"))
    name = service.get("metadata", {}).get("name")
    hosts = {str(url).removeprefix("https://").rstrip("/").lower() for url in urls if url}
    return hosts | {
        str(row["metadata"]["name"]).lower() for row in mapped if row.get("spec", {}).get("routeName") == name
    }


def write_evidence(path: Path, evidence: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8")


def main() -> int:
    evidence_path = Path(os.getenv("DEPLOYMENT_EVIDENCE_PATH", "/tmp/production-deployment-evidence.json"))
    evidence: dict[str, Any] = {
        "protocol": "cloud_run_production_release_gate_v1",
        "checked_environment_variable_values": False,
        "secret_values_recorded": False,
        "result": "pending",
    }
    try:
        name = required("CLOUD_RUN_SERVICE")
        scope = [f"--project={required('GCP_PROJECT')}", f"--region={required('GCP_REGION')}"]
        domain = required("PRODUCTION_DOMAIN").lower().removeprefix("https://").rstrip("/")
        minimum_commit = required("EXPECTED_MINIMUM_COMMIT")
        required_envs = {item.strip() for item in required("REQUIRED_ENV_NAMES").split(",") if item.strip()}

        service = gcloud("run", "services", "describe", name, *scope)
        revision_name = serving_revision(service)
        revision = gcloud("run", "revisions", "describe", revision_name, *scope)
        ready = any(
            row.get("type") == "Ready" and row.get("status") == "True"
            for row in revision.get("status", {}).get("conditions", [])
        )
        if not ready:
            raise RuntimeError(f"Serving revision {revision_name} is not Ready")

        deployed_commit = str(revision.get("metadata", {}).get("labels", {}).get("commit-sha") or "")
        if len(deployed_commit) != 40:
            raise RuntimeError("Serving revision has no 40-character commit-sha label")
        if not git_contains(minimum_commit, deployed_commit):
            raise RuntimeError(f"Deployed commit {deployed_commit} does not contain required commit {minimum_commit}")

        hosts = service_hosts(service, [])
        if domain not in hosts:
            # Only custom domains need the mapping list, so the default URL works without that permission.
            hosts = service_hosts(service, gcloud("beta", "run", "domain-mappings", "list", *scope))
        if domain not in hosts:
            raise RuntimeError(f"Production domain {domain} is not assigned to service {name}")

        present = {
            str(row.get("name")) for row in revision.get("spec", {}).get("containers", [{}])[0].get("env", [])
        }
        # Either name carries the database connection string.
        if "CLOUD_SQL_DATABASE_URL" in present:
            present.add("DATABASE_URL")
        missing = sorted(required_envs - present)
        if missing:
            raise RuntimeError(f"Missing Cloud Run environment variable names: {missing}")

        evidence.update({
            "service": name,
            "revision": revision_name,
            "image": revision["spec"]["containers"][0].get("image"),
            "deployed_commit": deployed_commit,
            "required_minimum_commit": minimum_commit,
            "minimum_commit_contained": True,
            "production_domain": domain,
            "production_domain_matches": True,
            "required_environment_variable_names": sorted(required_envs),
            "result": "success",
        })
        write_evidence(evidence_path, evidence)
        print(f"Cloud Run revision {revision_name} contains {minimum_commit} and serves {domain}")
        return 0
    except Exception as error:
        evidence.update({"result": "failure", "error_type": type(error).__name__, "error": str(error)})
        write_evidence(evidence_path, evidence)
        print(f"::error::{type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
