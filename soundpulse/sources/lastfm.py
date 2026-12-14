"""Last.fm scrobbles → Bronze plays, plus artist tags for genre.

user.getRecentTracks pages back through the whole scrobble history, so the
first run is the backfill and every later run asks only for scrobbles after
the watermark. A scrobble's timestamp is when the track STARTED.

Last.fm doesn't return a duration here, so ms_played is left null and Silver
fills in an estimate (flagged ms_estimated).

Genres: Spotify's artist genres are unreliable for Development Mode apps
since 2026, so artist.getTopTags is the genre source. Tags are cached in
Bronze and only fetched for artists that don't have them yet.

Env: LASTFM_API_KEY, LASTFM_USER
"""

from __future__ import annotations

import os

import duckdb

from ..common import BRONZE, http, iso, log, parse_ts, write_bronze

API = "https://ws.audioscrobbler.com/2.0/"

TAG_COLUMNS = {
    "artist_name": "VARCHAR",
    "tag": "VARCHAR",
    "tag_rank": "INTEGER",
    "tag_count": "INTEGER",
    "ingested_at": "TIMESTAMP",
}

# Tags people use that aren't genres.
NOT_GENRES = {"seen live", "favorites", "favourite", "favorite", "my favorites", "love",
              "awesome", "beautiful", "male vocalists", "female vocalists", "american",
              "british", "usa", "spotify", "albums i own", "under 2000 listeners"}


def configured() -> bool:
    return bool(os.getenv("LASTFM_API_KEY") and os.getenv("LASTFM_USER"))


def _call(method: str, **params):
    return http(API, params={"method": method, "api_key": os.environ["LASTFM_API_KEY"],
                             "format": "json", **params})


def normalize(t: dict) -> dict | None:
    if (t.get("@attr") or {}).get("nowplaying") or "date" not in t:
        return None
    started = parse_ts(int(t["date"]["uts"]))
    artist = t["artist"].get("#text") or t["artist"].get("name")
    return {
        "source": "lastfm",
        "source_play_id": f"{t['date']['uts']}|{artist}|{t.get('name')}",
        "played_at_utc": iso(started),
        "played_at_kind": "start",
        "ms_played": None,
        "ms_estimated": True,
        "track_name": t.get("name"),
        "artist_name": artist,
        "album_name": (t.get("album") or {}).get("#text"),
        "raw": {"uts": t["date"]["uts"], "mbid": t.get("mbid"),
                "artist_mbid": t["artist"].get("mbid"), "loved": t.get("loved")},
    }


def ingest(state: dict, max_pages: int = 400) -> int:
    if not configured():
        log("lastfm: not configured — skipping")
        return 0
    wm = state.get("lastfm_from_uts")
    rows, page, pages, newest = [], 1, 1, wm or 0
    while page <= pages and page <= max_pages:
        params = {"user": os.environ["LASTFM_USER"], "limit": 200, "page": page, "extended": 0}
        if wm:
            params["from"] = wm + 1
        res = _call("user.getrecenttracks", **params)
        rt = res.get("recenttracks", {})
        pages = int(rt.get("@attr", {}).get("totalPages", 1) or 1)
        for t in rt.get("track", []):
            row = normalize(t)
            if row:
                rows.append(row)
                newest = max(newest, int(t["date"]["uts"]))
        page += 1
    write_bronze("plays", "lastfm", rows)
    if newest:
        state["lastfm_from_uts"] = newest
    log(f"lastfm: {len(rows)} new scrobbles over {page - 1}/{pages} pages")
    return len(rows)


def known_tag_artists() -> set[str]:
    d = BRONZE / "artist_tags"
    if not any(d.rglob("*.parquet")):
        return set()
    con = duckdb.connect()
    try:
        return {r[0] for r in con.execute(
            f"SELECT DISTINCT lower(artist_name) FROM read_parquet('{d}/**/*.parquet', "
            f"union_by_name = true, hive_partitioning = false)").fetchall()}
    finally:
        con.close()


def ingest_tags(artists: list[str], limit: int = 300) -> int:
    """Fetch top tags for artists we have plays for but no tags yet."""
    if not os.getenv("LASTFM_API_KEY"):
        log("lastfm tags: no API key — skipping genre enrichment")
        return 0
    have = known_tag_artists()
    todo = [a for a in artists if a and a.lower() not in have][:limit]
    rows = []
    for a in todo:
        try:
            res = _call("artist.gettoptags", artist=a, autocorrect=1)
        except RuntimeError as e:
            log(f"lastfm tags: {a}: {e}")
            continue
        tags = (res.get("toptags") or {}).get("tag", [])
        kept = 0
        for t in tags:
            name = (t.get("name") or "").strip().lower()
            if not name or name in NOT_GENRES or name == a.lower():
                continue
            kept += 1
            rows.append({"artist_name": a, "tag": name, "tag_rank": kept, "tag_count": int(t.get("count") or 0)})
            if kept >= 5:
                break
        if not kept:  # remember the miss so we don't re-ask every run
            rows.append({"artist_name": a, "tag": None, "tag_rank": 0, "tag_count": 0})
    write_bronze("artist_tags", "lastfm", rows, TAG_COLUMNS)
    log(f"lastfm tags: tagged {len(todo)} artists ({len(rows)} tag rows)")
    return len(todo)
