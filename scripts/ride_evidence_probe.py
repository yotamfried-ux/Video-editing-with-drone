#!/usr/bin/env python3
"""EXP-17 probe: what the original recordings show about every rendered ride of one finished run (EVALUATION ONLY).

Reads the run's diagnostics (rendered windows, tracks) and the originals from R2 (GET only). Writes JSON text only: this
repository is public, so no image, crop or video leaves the job's temporary folder. The Ground Truth is not read.

  stance    the production look (pipeline.action_validity_runtime) at every rendered window, --reps times
  looks     each person described on their own from a sheet of large crops, without seeing anybody else, --reps times
  starts    (--starts, alone) the production second look at a ride's beginning: for the rides it applies to, and for
            every ride of 9 s or more when the first 6 s of the cut are kept from it
  others    (--tracks, alone) the production look at somebody else's track in the same window: who else could the
            tracker have bound, and do they ride?
  groups    (--groups, alone) the production grouping, replayed --reps times from the groups the clustering model proposed
            in that run; then each pair of --pairs once as if the model had put those two in one group
  looks     (--looks, alone) the raw answers of the production description for the rides named in --pairs, --reps times each
  pairs     the production pair check (pipeline.identity_pair_consensus) for every pair inside a reel, and for --pairs

usage: ride_evidence_probe.py --diagnostics DIR --out FILE [--reps 2] [--budget-usd 0.6] [--pairs 0143:0074,...] [--tracks 0126:10003,...]
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def index_of(name: str) -> str:
    found = re.search(r"_(\d{4})_D", name)
    return found.group(1) if found else name


def index_of_sha(member: str, rides: list[dict]) -> str:
    return next((index_of(r["source"]) for r in rides if r["sha"] in member), member)


def rides_of(diagnostics: Path) -> list[dict]:
    manifest = json.loads((diagnostics / "publishable_reel_manifest.json").read_text())
    rides = []
    for group, athlete in enumerate(manifest["athletes"]):
        for part in athlete["parts"]:
            names = {e["source_ref"]: e["source"] for e in part["action_evidence"]}
            for event in part["qualification_inputs"]["events"]:
                sha = event["source_sha256"]
                rides.append({"group": group, "sha": sha, "source": names[f"sha256:{sha}"],
                              "window": event["interval"]["rendered_window"],
                              "track": str(event["actor_track_uid"]).rsplit("#", 1)[1]})
    return rides


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--diagnostics", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--budget-usd", type=float, default=0.6)
    ap.add_argument("--pairs", default="")
    ap.add_argument("--starts", action="store_true")
    ap.add_argument("--tracks", default="")
    ap.add_argument("--groups", action="store_true")
    ap.add_argument("--looks", action="store_true")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="probe-")
    os.makedirs(os.path.join(tmp, "pipeline-debug"), exist_ok=True)
    os.environ.update({"TMP_DIR": tmp, "SPORTREEL_LLM_BUDGET_USD": str(a.budget_usd), "SPORTREEL_IDENTITY_CROPS": "6",
                       "SPORTREEL_LLM_DOWNSTREAM_RESERVE_USD": "0", "SPORTREEL_ACTION_VALIDITY": "1"})
    import config
    config.TMP_DIR = tmp
    from google.genai import types

    from integrations import llm_cost, r2_storage
    from integrations.gemini import genai
    from pipeline import action_validity_runtime as avr
    from pipeline import identity_looks, runtime_quality
    from pipeline import identity_pair_consensus as consensus
    from pipeline.perception import runtime as perception

    rides = rides_of(a.diagnostics)
    others = [pair.split(":") for pair in a.tracks.split(",") if pair]
    if others:                                    # only these recordings are downloaded and looked at
        rides = [{**r, "track": track} for index, track in others for r in rides if index_of(r["source"]) == index]
    client, bucket = r2_storage._client(), r2_storage._bucket()
    keys = [o["Key"] for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="raw/")
            for o in page.get("Contents", [])]
    sidecars = {}
    for path in (a.diagnostics / "sidecars").glob("*.perception.json"):
        payload = json.loads(path.read_text())
        sidecars[payload["source_sha256"]] = payload

    def ask(images: list[bytes], prompt: str) -> str:
        from pipeline.stages.analyzer import ask_for_json
        model = genai.GenerativeModel(model_name=avr.MODEL)
        parts = [types.Part.from_bytes(data=image, mime_type="image/jpeg") for image in images]
        return ask_for_json(lambda: (getattr(model.generate_content([*parts, prompt], request_options={"timeout": 90}),
                                             "text", "") or "").strip())

    videos: dict[str, str] = {}

    def fetch(ride: dict) -> None:
        # A site run uploads the same file under another name: the camera's own name finds it, the content proves it.
        for key in sorted(k for k in keys if k.endswith(ride["source"][ride["source"].find("DJI_"):])):
            path = os.path.join(tmp, os.path.basename(key))
            client.download_file(bucket, key, path)
            with open(path, "rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() == ride["sha"]:
                    videos[ride["sha"]] = path
                    return
        raise SystemExit(f"no original has the content of {ride['source']}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, {r["sha"]: r for r in rides}.values()))

    if a.starts:
        from pipeline import missed_moment_rescue as rescue
        trace = json.loads((a.diagnostics / "identity_trace.json").read_text())["persons"].values()
        who = {(p["source"], t): p["description"] for p in trace for t in p["track_ids"]}
        usual = rescue.MIN_SPAN_SEC, rescue.MIN_TRAVEL_FRAMES

        def begin(job: tuple[dict, float, str]) -> dict:
            ride, known, kind = job
            event = {"start": known, "end": ride["window"][1], "target_track_id": ride["track"],
                     "window_refinement": {"observed_running_from_sec": known}}
            person = {"description": who.get((ride["source"], ride["track"]), "the surfer"), "events": [event]}
            detections = perception._detections_from_payload(videos[ride["sha"]], sidecars[ride["sha"]])
            moved = rescue.find_earlier_starts(videos[ride["sha"]], [person], detections, "surfing")
            return {"index": index_of(ride["source"]), "kind": kind, "window": ride["window"], "told": known,
                    "moved": moved, **event["window_refinement"]}

        jobs = [(r, r["window"][0], "as_cut") for r in rides for _ in range(a.reps)]
        found = [begin(job) for job in jobs]          # the production limits
        rescue.MIN_SPAN_SEC, rescue.MIN_TRAVEL_FRAMES = 3.0, 0.0
        hidden = [(r, r["window"][0] + 6.0, "first_6s_hidden") for r in rides if r["window"][1] - r["window"][0] >= 9]
        with ThreadPoolExecutor(3) as pool:
            found += list(pool.map(begin, hidden))
        rescue.MIN_SPAN_SEC, rescue.MIN_TRAVEL_FRAMES = usual
        spent = round(sum(float(c.get("cost_usd") or 0) for c in llm_cost.snapshot()), 4)
        a.out.write_text(json.dumps({"schema": "sportreel.ride_evidence_probe.v1", "spent_usd": spent, "starts": found}, indent=1))
        print(f"starts={len(found)} spent=${spent}")
        return 0

    if a.groups or a.looks:
        from pipeline import identity_failsafe, identity_review
        from pipeline.stages import identity
        identity_failsafe.install()
        trace = json.loads((a.diagnostics / "identity_trace.json").read_text())
        by_name = {r["source"]: r["sha"] for r in rides}
        apps = {}
        for number, (key, person) in enumerate(trace["persons"].items()):
            sha = by_name.get(person["source"])
            if sha is None:                                    # never rendered, so its original was not fetched
                continue
            video = videos[sha]
            sidecar = Path(video + ".perception.json")
            sidecar.write_text(json.dumps(sidecars[sha]))
            perception.candidate_sidecar_paths = lambda path: [Path(path + ".perception.json")]
            events = [{"start": w[0], "end": w[1], "track_id": t, "target_track_id": t, "score": 8, "sport": "surfing",
                       "person_id": person["person_id"]} for w, t in zip(person["windows"], person["track_ids"] * len(person["windows"]))]
            detections = perception._detections_from_payload(video, sidecars[sha])
            sheet, evidence = runtime_quality._identity_sheet(video, {"id": f"n{number}"}, events, detections)
            apps[key] = {"path": video, "_clip_index": list(by_name).index(person["source"]), "_person_id": person["person_id"], "events": events,
                         "_description": person["description"], "thumbnail": sheet, "_sheet_crops": evidence.get("crops", 0),
                         "source_sha256": sha}

        if a.looks:
            wanted_rides = [(k, x) for k, x in apps.items() if index_of(k) in re.split("[:,]", a.pairs)]

            def describe(job: tuple[str, dict]) -> dict:
                key, app = job
                image = identity_looks.sheet(app["path"], app["events"], runtime_quality._load_detections(app["path"]))
                row = {"index": index_of(key), "image_bytes": len(image or b""), "answers": []}
                for _ in range(a.reps):
                    try:
                        raw = identity._ask_about_images(identity_looks.PROMPT, [image])
                        row["answers"].append(identity_looks.parse(raw) or {"unreadable": raw[-300:]})
                    except Exception as exc:  # noqa: BLE001 - what fails is the question
                        row["answers"].append({"error": f"{type(exc).__name__}: {exc}"[:300]})
                return row

            with ThreadPoolExecutor(4) as pool:                # as many at once as the production looks
                found = list(pool.map(describe, wanted_rides))
            spent = round(sum(float(c.get("cost_usd") or 0) for c in llm_cost.snapshot()), 4)
            a.out.write_text(json.dumps({"schema": "sportreel.ride_evidence_probe.v1", "spent_usd": spent, "looks": found}, indent=1))
            print(f"looks={len(found)} spent=${spent}")
            return 0

        def group(proposed: list[dict]) -> list[list[str]]:
            clusters = [{"description": c["description"], "appearances": [dict(apps[m]) for m in c["members"] if m in apps]}
                        for c in proposed]
            result = identity._post_process_clusters_inner([c for c in clusters if c["appearances"]], [])
            names = {app["path"]: index_of(key) for key, app in apps.items()}
            return [{"rides": sorted(names[x["path"]] for x in c["appearances"]), "confirmed": bool(c.get("_visual_verified"))}
                    for c in result]

        runs, forced = [], []
        requests: list[dict] = []
        identity_review.record_request = requests.append
        for _ in range(a.reps):
            requests.clear()
            groups = group(trace["layers"]["model"])
            runs.append({"groups": groups, "doubts": [[{k: p.get(k) for k in ("decision", "contradicting_features")}
                                                       | {"a": index_of_sha(p["a"], rides), "b": index_of_sha(p["b"], rides)}
                                                       for p in r["pair_evidence"] if p["decision"] != "MATCH"] for r in requests]})
        for pair in (p.split(":") for p in a.pairs.split(",") if p):
            members = [key for key in apps if index_of(key) in pair]
            forced.append({"pair": pair, "groups": group([{"description": apps[members[0]]["_description"], "members": members}])})
        spent = round(sum(float(c.get("cost_usd") or 0) for c in llm_cost.snapshot()), 4)
        a.out.write_text(json.dumps({"schema": "sportreel.ride_evidence_probe.v1", "spent_usd": spent, "runs": runs,
                                     "forced": forced}, indent=1, ensure_ascii=False))
        print(f"runs={len(runs)} forced={len(forced)} spent=${spent}")
        return 0

    def look(ride: dict) -> dict:
        video = videos[ride["sha"]]
        detections = perception._detections_from_payload(video, sidecars[ride["sha"]])
        event = {"start": ride["window"][0], "end": ride["window"][1], "target_track_id": ride["track"],
                 "track_id": ride["track"], "sport": "surfing", "event_type": "wave_catch", "score": 8}
        row = {k: ride[k] for k in ("group", "source", "window", "track")} | {"index": index_of(ride["source"])}
        try:
            row["stance"] = []
            for _ in range(a.reps):
                seen = avr.observe_event(dict(event), video, detections)
                row["stance"].append({"verdict": seen.get("verdict"), "basis": seen.get("basis"), "passes": [
                    {"times": c.get("crops") or c["times"], "states": (p or {}).get("states"), "confidence": (p or {}).get("confidence")}
                    for c, p in zip(seen.get("checks") or [], seen.get("passes") or [])]})
            person = {"id": f"g{ride['group']}t{ride['track']}"}
            sheet, evidence = runtime_quality._identity_sheet(video, person, [event], detections)
            row["sheet"] = evidence
            ride["sheet"] = Path(sheet).read_bytes() if sheet else None
            large = identity_looks.sheet(video, [event], detections)
            row["looks"] = [identity_looks.parse(ask([large], identity_looks.PROMPT)) for _ in range(a.reps)] if large else []
        except Exception as exc:  # noqa: BLE001 - one unreadable ride must not hide the others
            row["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return row

    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(look, rides))

    wanted = [] if others else [(x, y) for x, y in itertools.combinations(range(len(rides)), 2)
              if rides[x]["group"] == rides[y]["group"] or any(
                  {index_of(rides[x]["source"]), index_of(rides[y]["source"])} == set(pair.split(":"))
                  for pair in a.pairs.split(",") if pair)]

    def compare(pair: tuple[int, int]) -> dict:
        x, y = rides[pair[0]], rides[pair[1]]
        out = {"a": index_of(x["source"]), "b": index_of(y["source"])}
        if not x.get("sheet") or not y.get("sheet"):
            return {**out, "decision": "no_sheet"}
        seen = consensus.verify_pair(lambda prompt, images: ask(images, prompt), x["sheet"], y["sheet"])
        return {**out, **{k: seen[k] for k in ("decision", "matching_features", "contradicting_features")}}

    with ThreadPoolExecutor(3) as pool:
        pairs = list(pool.map(compare, wanted))
    spent = round(sum(float(c.get("cost_usd") or 0) for c in llm_cost.snapshot()), 4)
    a.out.write_text(json.dumps({"schema": "sportreel.ride_evidence_probe.v1", "model": avr.MODEL, "spent_usd": spent,
                                 "rides": rows, "pairs": pairs}, indent=1, ensure_ascii=False))
    print(f"rides={len(rows)} errors={sum('error' in r for r in rows)} pairs={len(pairs)} spent=${spent}")
    return 0 if all("error" not in r for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
