"""End-to-end: synthetic sources → Bronze → dbt Silver/Gold → gold JSON.

Runs the real pipeline in a scratch SOUNDPULSE_ROOT, so the repo's own
data/ is never touched.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("sp")
    shutil.copytree(REPO / "dbt", root / "dbt", ignore=shutil.ignore_patterns("target", "logs"))
    shutil.copytree(REPO / "config", root / "config")
    env = {**os.environ, "SOUNDPULSE_ROOT": str(root), "PYTHONPATH": str(REPO)}
    script = f"""
import sys; sys.path.insert(0, {str(REPO / 'tests')!r})
from pathlib import Path
import synth
from soundpulse.sources import spotify_export, lastfm
from soundpulse.enrich import strava, metar
from soundpulse.common import write_bronze
root = Path({str(root)!r})
plays = synth.write_spotify_export(root / 'exports' / 'spotify')
spotify_export.ingest(root / 'exports' / 'spotify')
spotify_export.ingest(root / 'exports' / 'spotify')   # re-import must not double count
write_bronze('plays', 'lastfm', [r for r in map(lastfm.normalize, synth.lastfm_scrobbles_for(plays)) if r])
write_bronze('strava_runs', 'strava', [r for r in map(strava.normalize, synth.strava_runs(plays)) if r], strava.RUN_COLUMNS)
# Sept plays map to KSGR, Oct plays to KAUS (Pflugerville) per config/home_stations.json.
write_bronze('weather_hourly', 'iem', metar.parse_csv(synth.iem_csv('SGR'), 'KSGR'), metar.WX_COLUMNS)
write_bronze('weather_hourly', 'iem', metar.parse_csv(synth.iem_csv('AUS'), 'KAUS'), metar.WX_COLUMNS)
write_bronze('artist_tags', 'lastfm', [
    {{'artist_name': 'Kendrick Lamar', 'tag': 'hip-hop', 'tag_rank': 1, 'tag_count': 100}},
], lastfm.TAG_COLUMNS)
# Keyless MusicBrainz genres land beside Last.fm's and are read the same way.
write_bronze('artist_tags', 'musicbrainz', [
    {{'artist_name': 'Daft Punk', 'tag': 'electronic', 'tag_rank': 1, 'tag_count': 12}},
], lastfm.TAG_COLUMNS)
"""
    subprocess.run([sys.executable, "-c", script], env=env, check=True, cwd=REPO)
    subprocess.run([sys.executable, str(REPO / "scripts" / "build.py")], env=env, check=True, cwd=REPO)
    doc = json.loads((root / "public_data_music_gold.json").read_text())
    return root, doc, json.loads((root / "exports" / "spotify" / "Streaming_History_Audio_2026_0.json").read_text())


def test_dbt_all_green(built):
    _, doc, _ = built
    d = doc["pipeline"]["dbt"]
    assert d["models_ok"] == d["models"] and d["tests_passed"] == d["tests"] and not d["tests_failed"]


def test_cross_source_dedupe(built):
    _, doc, _ = built
    src = {s["source"]: s for s in doc["sources"]}
    # Every duplicating scrobble is dropped; only the Last.fm-only one survives.
    assert src["lastfm"]["kept"] == 1
    assert src["lastfm"]["deduped"] == src["lastfm"]["staged"] - 1
    assert src["spotify_export"]["deduped"] == 0


def test_reimport_and_podcasts(built):
    root, doc, _ = built
    from tests import synth
    music = [p for p in synth.spotify_extended() if p.get("master_metadata_track_name")]
    assert doc["kpis"]["total_plays"] == len(music) + 1    # + the Last.fm-only scrobble


def test_pii_never_reaches_bronze(built):
    root, _, _ = built
    con = duckdb.connect()
    raw = con.execute(f"select string_agg(raw, '') from read_parquet('{root}/data/bronze/plays/**/*.parquet')").fetchone()[0]
    assert "203.0.113.9" not in raw and "ip_addr" not in raw and "user_agent" not in raw


def test_run_and_weather_joins(built):
    _, doc, _ = built
    r = doc["running"]["summary"]
    assert r["runs"] == 6 and r["runs_with_music"] == 6     # the Ride is excluded
    assert doc["running"]["tracks"]
    w = doc["weather"]
    assert w["coverage_pct"] > 90
    assert {s["icao"] for s in w["stations"]} >= {"KSGR", "KAUS"}
    assert {c["bucket"] for c in w["conditions"]} & {"Rain", "Thunderstorm", "Clear", "Overcast"}


def test_titles_match_across_versions(built):
    _, doc, _ = built
    names = [t["track_name"] for t in doc["top_tracks"]["all"]]
    assert sum("Fix You" in n for n in names) <= 1


def test_genres_and_windows(built):
    _, doc, _ = built
    assert set(doc["top_artists"]) == {"4w", "6m", "1y", "all"}
    genres = {g["genre"] for g in doc["genres"]["all"]}
    assert {"hip-hop", "electronic"} <= genres


def test_genre_source_follows_bronze_folder(built):
    root, _, _ = built
    con = duckdb.connect(str(root / "soundpulse.duckdb"), read_only=True)
    try:
        got = dict(con.execute(
            "select genre, any_value(genre_source) from silver.silver_play_context "
            "where genre in ('hip-hop', 'electronic') group by 1").fetchall())
    finally:
        con.close()
    assert got == {"hip-hop": "lastfm", "electronic": "musicbrainz"}


def test_public_file_hides_live_activity(built):
    from datetime import datetime, timedelta, timezone
    _, doc, _ = built
    assert "last_play_utc" not in doc["kpis"]
    assert set(doc["pipeline"]["watermarks"]) <= {"metar_through", "spotify_top_snapshot"}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    assert doc["recent"] and all(
        datetime.fromisoformat(p["played_end_utc"].replace("Z", "+00:00")) <= cutoff for p in doc["recent"])
