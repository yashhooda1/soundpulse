"""Deterministic synthetic data for tests ONLY. Never written to data/ in the
real repo, never exported to the site."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

ARTISTS = {
    "Kendrick Lamar": ["HUMBLE.", "DNA.", "Alright", "Money Trees"],
    "Drake": ["Nonstop", "Passionfruit", "God's Plan"],
    "Daft Punk": ["One More Time", "Harder, Better, Faster, Stronger", "Around the World"],
    "Travis Scott": ["SICKO MODE", "goosebumps", "FE!N"],
    "Coldplay": ["Viva La Vida", "Yellow", "Fix You (Remastered 2021)"],
}
START = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)


def spotify_extended(days: int = 60, seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    for d in range(days):
        t = START + timedelta(days=d, hours=rnd.randint(0, 10))
        for _ in range(rnd.randint(8, 25)):
            artist = rnd.choice(list(ARTISTS))
            track = rnd.choice(ARTISTS[artist])
            skipped = rnd.random() < 0.1
            ms = rnd.randint(5_000, 25_000) if skipped else rnd.randint(150_000, 260_000)
            t += timedelta(milliseconds=ms)
            out.append({
                "ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "platform": "ios", "ms_played": ms,
                "conn_country": "US", "ip_addr": "203.0.113.9", "user_agent_decrypted": "x",
                "master_metadata_track_name": track, "master_metadata_album_artist_name": artist,
                "master_metadata_album_album_name": "Album", "spotify_track_uri": f"spotify:track:{abs(hash(track)) % 10**8}",
                "episode_name": None, "reason_start": "trackdone", "reason_end": "fwdbtn" if skipped else "trackdone",
                "shuffle": True, "skipped": skipped, "offline": False, "incognito_mode": False,
            })
            if rnd.random() < 0.05:
                t += timedelta(minutes=rnd.randint(40, 180))   # session break
    # one podcast row that must be ignored
    out.append({"ts": "2026-09-02T01:00:00Z", "ms_played": 1_000_000, "master_metadata_track_name": None,
                "episode_name": "Some Podcast", "ip_addr": "203.0.113.9"})
    return out


def lastfm_scrobbles_for(plays: list[dict], every: int = 3) -> list[dict]:
    """Scrobbles duplicating every Nth Spotify play (same listen), as the API returns them."""
    out = []
    for p in plays[::every]:
        if not p.get("master_metadata_track_name") or p["ms_played"] < 30_000:
            continue
        end = datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        started = end - timedelta(milliseconds=p["ms_played"])
        out.append({"name": p["master_metadata_track_name"],
                    "artist": {"#text": p["master_metadata_album_artist_name"], "mbid": ""},
                    "album": {"#text": "Album"}, "mbid": "",
                    "date": {"uts": str(int(started.timestamp()))}})
    out.append({"name": "Only On Last.fm", "artist": {"#text": "Frank Ocean"}, "album": {"#text": "Blonde"},
                "date": {"uts": str(int((START + timedelta(days=3)).timestamp()))}})
    out.append({"name": "Now Playing", "artist": {"#text": "X"}, "@attr": {"nowplaying": "true"}})
    return out


def strava_runs(plays: list[dict], n: int = 6) -> list[dict]:
    """Runs placed over existing listening so the join has something to find."""
    runs = []
    for i, p in enumerate(plays[40::90][:n]):
        end = datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        start = end - timedelta(minutes=5)
        runs.append({"id": 1000 + i, "name": f"Morning Run {i}", "sport_type": "Run",
                     "start_date": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "elapsed_time": 2400,
                     "moving_time": 2300, "distance": 8046.7, "average_speed": 3.5, "average_heartrate": 150})
    runs.append({"id": 9999, "name": "Bike", "sport_type": "Ride", "start_date": "2026-09-05T12:00:00Z",
                 "elapsed_time": 3600, "distance": 30000, "average_speed": 8})
    return runs


def iem_csv(icao: str = "SGR", days: int = 62) -> str:
    rnd = random.Random(3)
    lines = ["station,valid,tmpf,dwpf,sknt,p01i,skyc1,wxcodes,metar"]
    for h in range(days * 24):
        t = START - timedelta(days=1) + timedelta(hours=h)
        wx = rnd.choice(["null", "null", "null", "RA", "-TSRA", "BR"])
        sky = rnd.choice(["CLR", "FEW", "BKN", "OVC"])
        lines.append(f"{icao},{t:%Y-%m-%d %H:%M},{rnd.randint(60, 95)},60,8,0.0,{sky},{wx},K{icao} ...")
    return "\n".join(lines)


def write_spotify_export(path) -> list[dict]:
    plays = spotify_extended()
    path.mkdir(parents=True, exist_ok=True)
    half = len(plays) // 2
    (path / "Streaming_History_Audio_2026_0.json").write_text(json.dumps(plays[:half]))
    (path / "Streaming_History_Audio_2026_1.json").write_text(json.dumps(plays[half:]))
    return plays
