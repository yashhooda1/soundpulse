"""Strava runs → Bronze, for the music × running join.

Only what the join needs: when each run started, how long it lasted, and a
few stats to show next to the soundtrack. Incremental on start time.

Env: STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, STRAVA_REFRESH_TOKEN
(the same three the site's api/strava.js uses).
"""

from __future__ import annotations

import os

from ..common import http, iso, log, parse_ts, write_bronze

RUN_COLUMNS = {
    "activity_id": "BIGINT",
    "name": "VARCHAR",
    "sport_type": "VARCHAR",
    "start_utc": "TIMESTAMP",
    "elapsed_s": "INTEGER",
    "moving_s": "INTEGER",
    "distance_m": "DOUBLE",
    "avg_speed_mps": "DOUBLE",
    "avg_hr": "DOUBLE",
    "ingested_at": "TIMESTAMP",
}

RUN_TYPES = {"Run", "TrailRun", "VirtualRun"}


def configured() -> bool:
    return all(os.getenv(k) for k in ("STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET", "STRAVA_REFRESH_TOKEN"))


def normalize(a: dict) -> dict | None:
    if (a.get("sport_type") or a.get("type")) not in RUN_TYPES:
        return None
    return {
        "activity_id": a["id"],
        "name": a.get("name"),
        "sport_type": a.get("sport_type") or a.get("type"),
        "start_utc": iso(parse_ts(a["start_date"])),
        "elapsed_s": a.get("elapsed_time"),
        "moving_s": a.get("moving_time"),
        "distance_m": a.get("distance"),
        "avg_speed_mps": a.get("average_speed"),
        "avg_hr": a.get("average_heartrate"),
    }


def ingest(state: dict, since_epoch: int | None = None) -> int:
    if not configured():
        log("strava: not configured — skipping runs")
        return 0
    tok = http("https://www.strava.com/oauth/token", data={
        "client_id": os.environ["STRAVA_CLIENT_ID"], "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
        "refresh_token": os.environ["STRAVA_REFRESH_TOKEN"], "grant_type": "refresh_token"})
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    after = state.get("strava_after_epoch") or since_epoch or 0
    rows, page, newest = [], 1, after
    while True:
        batch = http("https://www.strava.com/api/v3/athlete/activities",
                     params={"after": after, "per_page": 200, "page": page}, headers=auth) or []
        if not batch:
            break
        for a in batch:
            newest = max(newest, int(parse_ts(a["start_date"]).timestamp()))
            r = normalize(a)
            if r:
                rows.append(r)
        page += 1
    write_bronze("strava_runs", "strava", rows, RUN_COLUMNS)
    if newest:
        state["strava_after_epoch"] = newest
    log(f"strava: {len(rows)} new runs")
    return len(rows)
