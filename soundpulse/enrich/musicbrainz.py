"""MusicBrainz artist genres → Bronze artist_tags. No API key needed.

The fallback genre source when Last.fm isn't configured. For each artist we
have plays for but no tags yet: search MusicBrainz for an exact name match,
then look the artist up for its curated genres. Only genres from
MusicBrainz's curated list are used, never free-form tags: anyone can add a
tag, and the result is shown on a public page. Rows land in the same artist_tags dataset and shape
as Last.fm's, under source=musicbrainz/, so dbt reads both the same way.

MusicBrainz asks for at most one request a second and a User-Agent that says
who's calling (common.UA does), so this paces itself and caps each run.
"""

from __future__ import annotations

import time

from ..common import http, log, write_bronze
from ..sources.lastfm import NOT_GENRES, TAG_COLUMNS, known_tag_artists

API = "https://musicbrainz.org/ws/2"
PAUSE_S = 1.1


def _escape(name: str) -> str:
    # Lucene query syntax: quote the phrase and escape what breaks it.
    return name.replace("\\", "\\\\").replace('"', '\\"')


def pick_artist(name: str, results: list[dict]) -> dict | None:
    """The search hit whose name matches exactly (case-insensitive), best score first."""
    want = name.strip().casefold()
    hits = [a for a in results if (a.get("name") or "").strip().casefold() == want
            or any((al.get("name") or "").strip().casefold() == want for al in a.get("aliases") or [])]
    hits.sort(key=lambda a: -int(a.get("score") or 0))
    return hits[0] if hits and int(hits[0].get("score") or 0) >= 90 else None


def genre_rows(name: str, artist: dict, top: int = 5) -> list[dict]:
    """Up to `top` genre rows from the artist's curated genres (free-form tags are ignored)."""
    for key in ("genres",):
        ranked = sorted(artist.get(key) or [], key=lambda g: -int(g.get("count") or 0))
        rows, kept = [], 0
        for g in ranked:
            tag = (g.get("name") or "").strip().lower()
            if not tag or tag in NOT_GENRES or tag == name.lower() or int(g.get("count") or 0) < 1:
                continue
            kept += 1
            rows.append({"artist_name": name, "tag": tag, "tag_rank": kept,
                         "tag_count": int(g.get("count") or 0)})
            if kept >= top:
                break
        if rows:
            return rows
    return []


def ingest_tags(artists: list[str], limit: int = 100, budget_s: float = 90) -> int:
    """Fetch genres for artists we have plays for but no tags yet.

    Stops once `budget_s` seconds have gone by, or as soon as MusicBrainz
    turns a request away (it's busy, and backing off four times per artist is
    what made hourly runs take ten minutes). Whoever is left is untagged, so
    the next run picks them up.
    """
    have = known_tag_artists()
    todo = [a for a in artists if a and a.lower() not in have][:limit]
    rows, done, start = [], 0, time.monotonic()
    for a in todo:
        if time.monotonic() - start > budget_s:
            log(f"musicbrainz: time budget used, {len(todo) - done} artists left for the next run")
            break
        try:
            res = http(f"{API}/artist", params={"query": f'artist:"{_escape(a)}"', "limit": 5, "fmt": "json"}, tries=2)
            time.sleep(PAUSE_S)
            hit = pick_artist(a, (res or {}).get("artists") or [])
            found = []
            if hit:
                full = http(f"{API}/artist/{hit['id']}", params={"inc": "genres", "fmt": "json"}, tries=2)
                time.sleep(PAUSE_S)
                found = genre_rows(a, full or {})
        except RuntimeError as e:
            log(f"musicbrainz: {a}: {e}; stopping until the next run")
            break
        done += 1
        # Remember a miss so we don't re-ask every run.
        rows.extend(found or [{"artist_name": a, "tag": None, "tag_rank": 0, "tag_count": 0}])
    write_bronze("artist_tags", "musicbrainz", rows, TAG_COLUMNS)
    log(f"musicbrainz: looked up {done} of {len(todo)} artists ({sum(1 for r in rows if r['tag'])} genre rows)")
    return done
