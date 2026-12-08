"""Spotify Web API → Bronze (recently played + top-items snapshots).

Uses the endpoints that survived Spotify's February 2026 Development Mode
cut-down: /me/player/recently-played and /me/top/{type}. Both need a user
token, so this runs on a long-lived refresh token minted once with
scripts/spotify_auth.py (the app owner must have Premium in Dev Mode).

recently-played only ever returns the last 50 plays, which is why this runs
on a cron: the `after` cursor is the watermark, and each run picks up
whatever was played since the previous one. Anything older than 50 plays
between runs is lost to the API — the privacy export backfills that.

Env: SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_REFRESH_TOKEN
"""

from __future__ import annotations

import base64
import json
import os

from ..common import http, iso, log, parse_ts, utcnow, write_bronze

TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"

TOP_COLUMNS = {
    "snapshot_date": "DATE",
    "item_type": "VARCHAR",       # artists | tracks
    "time_range": "VARCHAR",      # short_term | medium_term | long_term
    "rank": "INTEGER",
    "spotify_id": "VARCHAR",
    "name": "VARCHAR",
    "artist_name": "VARCHAR",
    "genres": "VARCHAR",          # JSON array; Spotify may return [] for new apps
    "ingested_at": "TIMESTAMP",
}


def configured() -> bool:
    return all(os.getenv(k) for k in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "SPOTIFY_REFRESH_TOKEN"))


def access_token() -> str:
    basic = base64.b64encode(f"{os.environ['SPOTIFY_CLIENT_ID']}:{os.environ['SPOTIFY_CLIENT_SECRET']}".encode()).decode()
    tok = http(TOKEN_URL, headers={"Authorization": f"Basic {basic}"},
               data={"grant_type": "refresh_token", "refresh_token": os.environ["SPOTIFY_REFRESH_TOKEN"]})
    if tok.get("refresh_token") and tok["refresh_token"] != os.environ["SPOTIFY_REFRESH_TOKEN"]:
        # Spotify can rotate refresh tokens. Surface it loudly so the secret gets updated.
        print("::warning title=Spotify rotated the refresh token::update the SPOTIFY_REFRESH_TOKEN secret")
    return tok["access_token"]


def normalize_recent(item: dict) -> dict:
    t = item["track"]
    played = parse_ts(item["played_at"])
    artists = ", ".join(a["name"] for a in t.get("artists", []))
    return {
        "source": "spotify_api",
        "source_play_id": f"{item['played_at']}|{t.get('id')}",
        # Spotify only logs a recently-played entry once a track has played
        # 30s+, and stamps it when playback ended. Treat it as the end time.
        "played_at_utc": iso(played),
        "played_at_kind": "end",
        "ms_played": t.get("duration_ms"),
        "ms_estimated": True,   # API gives track length, not time listened
        "track_name": t.get("name"),
        "artist_name": t["artists"][0]["name"] if t.get("artists") else None,
        "album_name": (t.get("album") or {}).get("name"),
        "spotify_track_uri": t.get("uri"),
        "isrc": (t.get("external_ids") or {}).get("isrc"),
        "raw": {"played_at": item["played_at"], "track_id": t.get("id"), "artists": artists,
                "context": (item.get("context") or {}).get("type")},
    }


def ingest(state: dict) -> int:
    if not configured():
        log("spotify api: not configured — skipping")
        return 0
    token = access_token()
    auth = {"Authorization": f"Bearer {token}"}
    wm = state.get("spotify_api_after_ms")

    params = {"limit": 50}
    if wm:
        params["after"] = wm
    data = http(f"{API}/me/player/recently-played", params=params, headers=auth) or {}
    items = data.get("items", [])
    rows = [normalize_recent(i) for i in items if i.get("track")]
    write_bronze("plays", "spotify_api", rows)
    if items:
        newest = max(parse_ts(i["played_at"]) for i in items)
        state["spotify_api_after_ms"] = int(newest.timestamp() * 1000)
    log(f"spotify api: {len(rows)} new recently-played rows (watermark {state.get('spotify_api_after_ms')})")

    # Top items: one snapshot per day is plenty.
    today = utcnow().date().isoformat()
    if state.get("spotify_top_snapshot") != today:
        top_rows = []
        for kind in ("artists", "tracks"):
            for rng in ("short_term", "medium_term", "long_term"):
                res = http(f"{API}/me/top/{kind}", params={"limit": 50, "time_range": rng}, headers=auth) or {}
                for rank, it in enumerate(res.get("items", []), 1):
                    top_rows.append({
                        "snapshot_date": today, "item_type": kind, "time_range": rng, "rank": rank,
                        "spotify_id": it.get("id"), "name": it.get("name"),
                        "artist_name": it["artists"][0]["name"] if kind == "tracks" and it.get("artists") else it.get("name"),
                        "genres": json.dumps(it.get("genres") or []),
                    })
        write_bronze("spotify_top", "spotify_api", top_rows, TOP_COLUMNS)
        state["spotify_top_snapshot"] = today
        log(f"spotify api: top-items snapshot, {len(top_rows)} rows")
    return len(rows)
