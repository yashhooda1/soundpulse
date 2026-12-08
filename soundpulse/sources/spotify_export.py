"""Spotify privacy export → Bronze plays.

Handles both export flavours Spotify hands out:

* Extended streaming history (my_spotify_data.zip → "Spotify Extended
  Streaming History/Streaming_History_Audio_*.json"). Full lifetime, one
  record per stream, `ts` is the UTC time the stream ENDED.
* Account data (StreamingHistory_music_*.json). Last 12 months only, minute
  precision, `endTime` is UTC.

PII is dropped at the door: ip_addr, user_agent_decrypted and username never
reach Bronze. conn_country is kept (it is what lets Silver skip the home
weather join for plays abroad).

Podcast and audiobook rows are skipped: this is a music pipeline.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from ..common import iso, log, parse_ts, write_bronze

DROP = {"ip_addr", "ip_addr_decrypted", "user_agent_decrypted", "username"}


def _iter_json_files(path: Path):
    if path.is_file() and path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            for name in sorted(z.namelist()):
                base = name.rsplit("/", 1)[-1]
                if base.endswith(".json") and ("Streaming_History_Audio" in base or base.startswith("StreamingHistory_music") or base.startswith("endsong")):
                    yield name, json.loads(z.read(name).decode("utf-8"))
    elif path.is_dir():
        for p in sorted(path.rglob("*.json")):
            if "Streaming_History_Audio" in p.name or p.name.startswith("StreamingHistory_music") or p.name.startswith("endsong"):
                yield str(p), json.loads(p.read_text(encoding="utf-8"))
    elif path.is_file() and path.suffix == ".json":
        yield str(path), json.loads(path.read_text(encoding="utf-8"))


def _play_id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:20]


def normalize(rec: dict) -> dict | None:
    if "ts" in rec:  # extended history
        track = rec.get("master_metadata_track_name")
        if not track:  # podcast / audiobook / unavailable track
            return None
        ended = parse_ts(rec["ts"])
        clean = {k: v for k, v in rec.items() if k not in DROP}
        return {
            "source": "spotify_export",
            "source_play_id": _play_id(rec["ts"], rec.get("spotify_track_uri"), rec.get("ms_played")),
            "played_at_utc": iso(ended),
            "played_at_kind": "end",
            "ms_played": rec.get("ms_played"),
            "ms_estimated": False,
            "track_name": track,
            "artist_name": rec.get("master_metadata_album_artist_name"),
            "album_name": rec.get("master_metadata_album_album_name"),
            "spotify_track_uri": rec.get("spotify_track_uri"),
            "skipped": bool(rec.get("skipped")) if rec.get("skipped") is not None else None,
            "reason_end": rec.get("reason_end"),
            "shuffle": rec.get("shuffle"),
            "platform": rec.get("platform"),
            "conn_country": rec.get("conn_country"),
            "raw": clean,
        }
    if "endTime" in rec:  # account-data export
        if not rec.get("trackName"):
            return None
        ended = parse_ts(rec["endTime"])
        return {
            "source": "spotify_export",
            "source_play_id": _play_id(rec["endTime"], rec.get("artistName"), rec.get("trackName")),
            "played_at_utc": iso(ended),
            "played_at_kind": "end",
            "ms_played": rec.get("msPlayed"),
            "ms_estimated": False,
            "track_name": rec.get("trackName"),
            "artist_name": rec.get("artistName"),
            "raw": rec,
        }
    return None


def ingest(path: str | Path) -> int:
    path = Path(path)
    rows, seen = [], set()
    for name, records in _iter_json_files(path):
        n = 0
        for rec in records if isinstance(records, list) else []:
            row = normalize(rec)
            if row and row["source_play_id"] not in seen:
                seen.add(row["source_play_id"])
                rows.append(row)
                n += 1
        log(f"spotify export: {n:>6} music plays from {name.rsplit('/', 1)[-1]}")
    out = write_bronze("plays", "spotify_export", rows)
    log(f"spotify export: wrote {len(rows)} rows → {out}")
    return len(rows)
