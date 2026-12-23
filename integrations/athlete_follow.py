"""Tell followers of an athlete that a new reel of that athlete is on Discover.

A customer who bought a reel can ask to be told about more reels of the same athlete (`athlete_follows`). The web
API sends the e-mails, because it holds the mail provider's key; it also makes sure that nobody is told twice about
one reel. Sending is best effort: a failure never fails a delivery.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)


def _notify_via_api(reel_id: str) -> int:
    endpoint = os.getenv("SPORTREEL_NOTIFICATION_API", "").strip()
    secret = os.getenv("OPERATOR_SECRET", "").strip()
    if not endpoint or not secret:
        raise RuntimeError("SPORTREEL_NOTIFICATION_API and OPERATOR_SECRET are not configured")
    request = urllib.request.Request(
        urllib.parse.urljoin(endpoint, "/api/operator/reels/notify-followers"),
        data=json.dumps({"reel_id": reel_id}).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-operator-secret": secret}, method="POST")
    with urllib.request.urlopen(request, timeout=60) as response:
        return int(json.loads(response.read()).get("notified") or 0)


def notify_athlete_followers(client, reel_id: str, athlete_id: str | None, send=_notify_via_api) -> int:
    """Have every follower of `athlete_id` told about `reel_id`. Returns how many people were told."""
    from integrations import qualification
    if qualification.active():
        qualification.record("notification_skipped", channel="athlete_follow", reel_id=reel_id)
        return 0
    if not athlete_id:
        return 0
    try:
        if not client.table("athlete_follows").select("id").eq("athlete_id", athlete_id).limit(1).execute().data:
            return 0
        return send(reel_id)
    except Exception as exc:
        logger.warning("Follower notification skipped for reel %s: %s", reel_id, exc)
        return 0
