"""SoundPulse ingestion — every configured source → Bronze.

    python scripts/ingest.py                 # all API sources + enrichment
    python scripts/ingest.py --only spotify  # one source

Each source skips itself when its credentials aren't set, so the same
command works locally with nothing configured and in CI with everything.
A failing source logs and moves on; the run fails only if every configured
source failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb  # noqa: E402

from soundpulse.common import BRONZE, ROOT, load_state, log, save_state  # noqa: E402
from soundpulse.enrich import metar, musicbrainz, strava  # noqa: E402
from soundpulse.sources import apple_music, lastfm, spotify_api  # noqa: E402


def play_dates_by_station() -> dict[str, tuple[date, date]]:
    """First and last local play date per home/trip station, from Bronze plays."""
    cfg = json.loads((ROOT / "config" / "home_stations.json").read_text())
    if not any((BRONZE / "plays").rglob("*.parquet")):
        return {}
    con = duckdb.connect()
    try:
        first, last = con.execute(
            f"SELECT min(played_at_utc AT TIME ZONE 'UTC' AT TIME ZONE '{cfg['timezone']}')::DATE, "
            f"max(played_at_utc AT TIME ZONE 'UTC' AT TIME ZONE '{cfg['timezone']}')::DATE "
            f"FROM read_parquet('{BRONZE}/plays/**/*.parquet', hive_partitioning=false)").fetchone()
    finally:
        con.close()
    needs: dict[str, tuple[date, date]] = {}
    for r in cfg["home"] + [t for t in cfg.get("trips", []) if not t.get("_example")]:
        lo, hi = date.fromisoformat(r["from"]), date.fromisoformat(r["to"])
        if hi < first or lo > last:
            continue
        start, end = max(lo, first), min(hi, last)
        if r["icao"] in needs:
            start = min(start, needs[r["icao"]][0])
            end = max(end, needs[r["icao"]][1])
        needs[r["icao"]] = (start, end)
    return needs


def artists_needing_tags() -> list[str]:
    if not any((BRONZE / "plays").rglob("*.parquet")):
        return []
    con = duckdb.connect()
    try:
        # Most-played first, so a capped run tags the artists that matter.
        return [r[0] for r in con.execute(
            f"SELECT artist_name FROM read_parquet('{BRONZE}/plays/**/*.parquet', hive_partitioning=false) "
            f"WHERE artist_name IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC").fetchall()]
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["spotify", "lastfm", "apple", "strava", "metar", "tags", "musicbrainz"])
    args = ap.parse_args()

    state = load_state()
    steps = [
        ("spotify", spotify_api.configured, lambda: spotify_api.ingest(state)),
        ("lastfm", lastfm.configured, lambda: lastfm.ingest(state)),
        ("apple", apple_music.configured, lambda: apple_music.ingest_api(state)),
        ("strava", strava.configured, lambda: strava.ingest(state, since_epoch=1483228800)),  # 2017-01-01
        ("metar", lambda: True, lambda: metar.ingest(state, play_dates_by_station())),
        # Tags need only the API key, not a Last.fm user: they're looked up
        # for every artist in Bronze plays, Spotify's included.
        ("tags", lambda: bool(os.getenv("LASTFM_API_KEY")), lambda: lastfm.ingest_tags(artists_needing_tags())),
        # Keyless genre fallback for every artist Last.fm didn't tag (all of
        # them when there's no Last.fm key).
        ("musicbrainz", lambda: True, lambda: musicbrainz.ingest_tags(artists_needing_tags())),
    ]
    configured, failed = 0, []
    for name, is_on, run in steps:
        if args.only and args.only != name:
            continue
        if not is_on():
            log(f"{name}: not configured — skipping")
            continue
        configured += 1
        try:
            run()
        except Exception as e:  # one broken source shouldn't block the rest
            failed.append(name)
            print(f"::warning title={name} ingest failed::{e}")
        save_state(state)   # persist watermarks after every step

    if configured and len(failed) == configured:
        print("::error title=All sources failed::nothing was ingested")
        return 1
    log(f"done — {configured} configured, {len(failed)} failed {failed or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
