#!/usr/bin/env python3
"""Every workflow file must be one that GitHub can start.

A step without `run` or `uses` makes GitHub reject the whole file: no job starts and a pull request shows no failed
check. A deleted test left such a step behind and silently switched off the security scans.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def problems(text: str) -> list[str]:
    data = yaml.safe_load(text)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict) or not jobs:
        return ["no jobs"]
    found: list[str] = []
    for name, job in jobs.items():
        needs = job.get("needs") or []
        for need in [needs] if isinstance(needs, str) else needs:
            if need not in jobs:
                found.append(f"{name}: needs unknown job {need}")
        if "uses" in job:
            continue
        if "runs-on" not in job or not job.get("steps"):
            found.append(f"{name}: no runner or no steps")
        for index, step in enumerate(job.get("steps") or [], start=1):
            if bool(str(step.get("run") or "").strip()) == bool(step.get("uses")):
                found.append(f"{name}: step {index} ({step.get('name')}) needs exactly one of run / uses")
    return found


def main() -> None:
    broken = "jobs:\n  a:\n    runs-on: x\n    steps:\n      - name: left behind\n"
    assert problems(broken) == ["a: step 1 (left behind) needs exactly one of run / uses"], problems(broken)
    assert problems(broken + "        run: echo ok\n") == []
    files = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
    assert files
    bad = {path.name: found for path in files if (found := problems(path.read_text(encoding="utf-8")))}
    assert not bad, bad
    print(f"PASS {len(files)} workflow files can start")


if __name__ == "__main__":
    main()
