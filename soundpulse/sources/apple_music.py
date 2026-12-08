"""Apple Music → Bronze plays, from the privacy export and the MusicKit API.

Privacy export (privacy.apple.com → "Apple Media Services information"):
  * "Apple Music Play Activity.csv" — one row per play event with start/end
    timestamps. Used when present.
  * "Apple Music - Play History Daily Tracks.csv" — daily rollup with the
    hours a track was played. Fallback only; timestamps are hour-precision.

MusicKit API (/v1/me/recent/played/tracks): returns the most recent tracks
but NO play timestamps. The pipeline snapshots the list each run and treats
tracks that appear ahead of the previous snapshot's head as played since the
last run (played_at_kind = 'first_seen'). That's an approximation and it's
labelled as one all the way to the site.

Env (API only): APPLE_MUSIC_TEAM_ID, APPLE_MUSIC_KEY_ID, APPLE_MUSIC_PRIVATE_KEY
(the .p8 contents), APPLE_MUSIC_USER_TOKEN (minted once with tools/apple-auth.html).
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from ..common import http, iso, log, parse_ts, utcnow, write_bronze

API = "https://api.music.apple.com/v1"


def _pid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:20]


def _get(row: dict, *names):
    for n in names:
        if row.get(n) not in (None, ""):
            return row[n]
    return None


# ── Privacy export ───────────────────────────────────────────────────────────

def _iter_csvs(path: Path):
    want = ("Play Activity", "Play History Daily Tracks")
    if path.is_file() and path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.endswith(".csv") and any(w in name for w in want):
                    yield name, io.StringIO(z.read(name).decode("utf-8-sig"))
            # Apple nests a second zip inside the first.
            for name in z.namelist():
                if name.endswith(".zip"):
                    inner = zipfile.ZipFile(io.BytesIO(z.read(name)))
                    for n2 in inner.namelist():
                        if n2.endswith(".csv") and any(w in n2 for w in want):
                            yield n2, io.StringIO(inner.read(n2).decode("utf-8-sig"))
    else:
        files = [path] if path.is_file() else sorted(path.rglob("*.csv"))
        for p in files:
            if any(w in p.name for w in want):
                yield str(p), io.StringIO(p.read_text(encoding="utf-8-sig"))


def normalize_activity(r: dict) -> dict | None:
    if (r.get("Event Type") or "PLAY_END") not in ("PLAY_END", "PLAY_START", ""):
        return None
    song = _get(r, "Song Name", "Content Name")
    if not song:
        return None
    end = parse_ts(_get(r, "Event End Timestamp", "Event Received Timestamp"))
    start = parse_ts(_get(r, "Event Start Timestamp"))
    when, kind = (end, "end") if end else (start, "start")
    if not when:
        return None
    ms = _get(r, "Play Duration Milliseconds")
    return {
        "source": "apple_export",
        "source_play_id": _pid(when.isoformat(), song, _get(r, "Album Name")),
        "played_at_utc": iso(when),
        "played_at_kind": kind,
        "ms_played": int(float(ms)) if ms else None,
        "ms_estimated": ms is None,
        "track_name": song,
        "artist_name": _get(r, "Artist Name", "Container Artist Name"),
        "album_name": _get(r, "Album Name", "Container Album Name"),
        "skipped": (r.get("End Reason Type") or "").upper() in ("TRACK_SKIPPED_FORWARDS", "MANUALLY_SELECTED_PLAYBACK_OF_A_DIFF_ITEM"),
        "reason_end": r.get("End Reason Type"),
        "conn_country": r.get("IP Country Code"),
        "platform": r.get("Device Type"),
        "raw": {k: v for k, v in r.items() if k in (
            "Event Type", "End Reason Type", "Media Duration In Milliseconds",
            "Source Type", "Container Type", "Feature Name")},
    }


def normalize_daily(r: dict) -> list[dict]:
    desc = r.get("Track Description") or ""
    if " - " not in desc:
        return []
    artist, song = desc.split(" - ", 1)
    day = r.get("Date Played")
    if not day or len(day) != 8:
        return []
    hours = [h.strip() for h in (r.get("Hours") or "12").split(",") if h.strip().isdigit()]
    plays = max(int(r.get("Play Count") or 1), 1)
    total_ms = int(r.get("Play Duration Milliseconds") or 0)
    out = []
    # Spread the day's plays across the hours Apple says they happened in.
    # Apple's hours are UTC.
    for i in range(plays):
        h = int(hours[i % len(hours)]) if hours else 12
        when = datetime(int(day[:4]), int(day[4:6]), int(day[6:]), h, 30, tzinfo=timezone.utc)
        out.append({
            "source": "apple_export",
            "source_play_id": _pid("daily", day, desc, i),
            "played_at_utc": iso(when),
            "played_at_kind": "hour",
            "ms_played": total_ms // plays if total_ms else None,
            "ms_estimated": not total_ms,
            "track_name": song,
            "artist_name": artist,
            "conn_country": r.get("Country"),
            "skipped": int(r.get("Skip Count") or 0) >= plays,
            "raw": {"daily": True, "hours": r.get("Hours"), "play_count": plays},
        })
    return out


def ingest_export(path: str | Path) -> int:
    path = Path(path)
    activity, daily = [], []
    for name, fh in _iter_csvs(path):
        reader = csv.DictReader(fh)
        if "Play Activity" in name:
            activity += [x for x in map(normalize_activity, reader) if x]
        else:
            for r in reader:
                daily += normalize_daily(r)
        log(f"apple export: read {name.rsplit('/', 1)[-1]}")
    rows = activity or daily   # never both: they describe the same plays
    write_bronze("plays", "apple_export", rows)
    log(f"apple export: wrote {len(rows)} rows ({'play activity' if activity else 'daily tracks'})")
    return len(rows)


# ── MusicKit API ─────────────────────────────────────────────────────────────

def configured() -> bool:
    return all(os.getenv(k) for k in ("APPLE_MUSIC_TEAM_ID", "APPLE_MUSIC_KEY_ID",
                                      "APPLE_MUSIC_PRIVATE_KEY", "APPLE_MUSIC_USER_TOKEN"))


def developer_token(ttl_s: int = 3600) -> str:
    import jwt  # PyJWT[crypto]; only needed when Apple Music is configured
    now = int(time.time())
    return jwt.encode({"iss": os.environ["APPLE_MUSIC_TEAM_ID"], "iat": now, "exp": now + ttl_s},
                      os.environ["APPLE_MUSIC_PRIVATE_KEY"].replace("\\n", "\n"),
                      algorithm="ES256", headers={"kid": os.environ["APPLE_MUSIC_KEY_ID"]})


def diff_new(previous_ids: list[str], current_ids: list[str]) -> list[int]:
    """Indexes in `current` played since the snapshot `previous` was taken.

    The list is most-recent-first. Everything ahead of the first position
    where the previous head re-appears is new. If the previous head isn't
    in the list at all, everything is new (more plays than the page holds).
    """
    if not previous_ids:
        return []          # first run only seeds the snapshot
    head = previous_ids[0]
    if head in current_ids:
        return list(range(current_ids.index(head)))
    return list(range(len(current_ids)))


def ingest_api(state: dict) -> int:
    if not configured():
        log("apple music api: not configured — skipping")
        return 0
    headers = {"Authorization": f"Bearer {developer_token()}",
               "Music-User-Token": os.environ["APPLE_MUSIC_USER_TOKEN"]}
    items = []
    for offset in (0, 30):
        res = http(f"{API}/me/recent/played/tracks", params={"limit": 30, "offset": offset,
                                                             "types": "songs,library-songs"}, headers=headers) or {}
        items += res.get("data", [])
    ids = [i["id"] for i in items]
    new_idx = diff_new(state.get("apple_recent_ids", []), ids)
    now = utcnow()
    last = parse_ts(state.get("apple_recent_at")) or now
    rows = []
    for rank, i in enumerate(new_idx):
        a = items[i].get("attributes", {})
        # Spread the unknown play times evenly between the two snapshots,
        # newest first, so the plays keep their order.
        frac = (rank + 0.5) / max(len(new_idx), 1)
        when = now - (now - last) * frac
        rows.append({
            "source": "apple_api",
            "source_play_id": _pid(items[i]["id"], iso(now), rank),
            "played_at_utc": iso(when),
            "played_at_kind": "first_seen",
            "ms_played": a.get("durationInMillis"),
            "ms_estimated": True,
            "track_name": a.get("name"),
            "artist_name": a.get("artistName"),
            "album_name": a.get("albumName"),
            "isrc": a.get("isrc"),
            "raw": {"id": items[i]["id"], "window_start": iso(last), "window_end": iso(now)},
        })
    write_bronze("plays", "apple_api", rows)
    state["apple_recent_ids"] = ids
    state["apple_recent_at"] = now.isoformat()
    log(f"apple music api: {len(rows)} new plays since {iso(last)}")
    return len(rows)
