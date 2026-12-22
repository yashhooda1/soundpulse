"""Historical METARs → Bronze hourly weather, for the music × weather join.

Source: Iowa Environmental Mesonet ASOS archive (free, no key), which keeps
the routine METARs for every US airport back decades. Same observations
METAR Stream ingests live; this is the archive side.

Fetched per station from the first play date that maps to it, then
incrementally from a per-station watermark. When an older export moves a
station's first play date back, the missing years before what Bronze already
holds are fetched once. A station stops being fetched after the last play
date that maps to it (a past home airport isn't fetched forever). Silver classifies each
observation into a condition (rain / storm / clear / cloudy / fog …).
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

import duckdb

from ..common import BRONZE, http, iso, log, write_bronze

IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"

WX_COLUMNS = {
    "icao": "VARCHAR",
    "obs_utc": "TIMESTAMP",
    "temp_f": "DOUBLE",
    "dewpoint_f": "DOUBLE",
    "wind_kt": "DOUBLE",
    "precip_in": "DOUBLE",
    "sky": "VARCHAR",
    "wxcodes": "VARCHAR",
    "metar": "VARCHAR",
    "ingested_at": "TIMESTAMP",
}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_csv(text: str, icao: str) -> list[dict]:
    rows = []
    lines = [l for l in text.splitlines() if l and not l.startswith("#")]
    for r in csv.DictReader(io.StringIO("\n".join(lines))):
        valid = r.get("valid")
        if not valid:
            continue
        ts = datetime.strptime(valid, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        rows.append({
            "icao": icao,
            "obs_utc": iso(ts),
            "temp_f": _f(r.get("tmpf")),
            "dewpoint_f": _f(r.get("dwpf")),
            "wind_kt": _f(r.get("sknt")),
            "precip_in": _f(r.get("p01i")),
            "sky": None if r.get("skyc1") in (None, "", "null", "M") else r["skyc1"],
            "wxcodes": None if r.get("wxcodes") in (None, "", "null", "M") else r["wxcodes"],
            "metar": r.get("metar"),
        })
    return rows


def fetch(icao: str, start: date, end: date) -> list[dict]:
    station = icao[1:] if len(icao) == 4 and icao.startswith("K") else icao
    params = [("station", station), ("tz", "Etc/UTC"), ("format", "onlycomma"),
              ("latlon", "no"), ("missing", "null"), ("trace", "0.0001"),
              ("report_type", "3"),  # routine hourly METARs
              ("year1", start.year), ("month1", start.month), ("day1", start.day),
              ("year2", end.year), ("month2", end.month), ("day2", end.day)]
    params += [("data", d) for d in ("tmpf", "dwpf", "sknt", "p01i", "skyc1", "wxcodes", "metar")]
    from urllib.parse import urlencode
    text = http(f"{IEM}?{urlencode(params)}", as_text=True)
    return parse_csv(text or "", icao)


def earliest_in_bronze(icao: str) -> date | None:
    """First observation date already in Bronze for a station, if any."""
    if not any((BRONZE / "weather_hourly").rglob("*.parquet")):
        return None
    con = duckdb.connect()
    try:
        d = con.execute(
            f"SELECT min(obs_utc)::DATE FROM read_parquet('{BRONZE}/weather_hourly/**/*.parquet', "
            f"hive_partitioning=false, union_by_name=true) WHERE icao = ?", [icao]).fetchone()[0]
    finally:
        con.close()
    return d


def _year_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """Split [start, end) into calendar-year requests. IEM's end date is
    exclusive, so each year's request ends on Jan 1 of the next year; ending
    on Dec 31 dropped every New Year's Eve."""
    chunks = []
    for y in range(start.year, end.year + 1):
        lo, hi = max(start, date(y, 1, 1)), min(end, date(y + 1, 1, 1))
        if lo < hi:
            chunks.append((lo, hi))
    return chunks


def _fetch_span(icao: str, start: date, end: date, newest_first: bool = False) -> tuple[int, date | None]:
    """Fetch [start, end) a year per request (a few MB each at most) and stop
    at the first failure, so what's fetched stays one unbroken range.
    newest_first walks back from `end`, for backfills that must stay joined
    to what Bronze already holds. Returns rows written and the last date
    fetched (going forward) without error, inclusive."""
    chunks = _year_chunks(start, end)
    total, done = 0, None
    for lo, hi in (reversed(chunks) if newest_first else chunks):
        try:
            rows = fetch(icao, lo, hi)
        except RuntimeError as e:
            log(f"metar: {icao} {lo}–{hi} failed: {e}")
            break
        write_bronze("weather_hourly", "iem", rows, WX_COLUMNS)
        total += len(rows)
        done = hi - timedelta(days=1)
    return total, done


def days_in_bronze(icao: str, days: list[date]) -> set[date]:
    """Which of `days` already have at least one observation in Bronze."""
    if not days or not any((BRONZE / "weather_hourly").rglob("*.parquet")):
        return set()
    con = duckdb.connect()
    try:
        rows = con.execute(
            f"SELECT DISTINCT obs_utc::DATE FROM read_parquet('{BRONZE}/weather_hourly/**/*.parquet', "
            f"hive_partitioning=false, union_by_name=true) WHERE icao = ? AND obs_utc::DATE IN "
            f"({', '.join('?' for _ in days)})", [icao, *days]).fetchall()
    finally:
        con.close()
    return {r[0] for r in rows}


def _repair_new_years_eves(icao: str, first: date, through: date) -> int:
    """One-time fix for the Dec 31 gap the old year split left in Bronze."""
    eves = [date(y, 12, 31) for y in range(first.year, through.year + 1)
            if first <= date(y, 12, 31) <= through]
    have = days_in_bronze(icao, eves)
    total = 0
    for d in eves:
        if d in have:
            continue
        try:
            rows = fetch(icao, d, d + timedelta(days=1))
        except RuntimeError as e:
            log(f"metar: {icao} {d} repair failed: {e}")
            return -1
        write_bronze("weather_hourly", "iem", rows, WX_COLUMNS)
        total += len(rows)
    return total


def ingest(state: dict, needs: dict[str, tuple[date, date]]) -> int:
    """needs: icao → (first, last) local date we have plays for at that station."""
    marks = state.setdefault("metar_through", {})
    today = datetime.now(timezone.utc).date()
    total = 0
    for icao, (first, last) in sorted(needs.items()):
        want_from = first - timedelta(days=1)
        # Backfill: an older export can move the first play date back past
        # what's already in Bronze. Fetch that gap once; the watermark below
        # only ever moves forward.
        held_from = earliest_in_bronze(icao) if icao in marks else None
        # A few days' slack so a station that was down on the first day isn't
        # asked for that day again every hour.
        if held_from and (held_from - want_from).days > 3:
            n, _ = _fetch_span(icao, want_from, held_from, newest_first=True)
            total += n
            log(f"metar: {icao} backfilled {want_from}–{held_from - timedelta(days=1)} ({n} obs)")
        repaired = state.setdefault("metar_dec31_repaired", [])
        if icao in marks and icao not in repaired:
            n = _repair_new_years_eves(icao, want_from, date.fromisoformat(marks[icao]))
            if n >= 0:
                repaired.append(icao)
                total += n
                log(f"metar: {icao} filled missing Dec 31s ({n} obs)")
        start = date.fromisoformat(marks[icao]) + timedelta(days=1) if icao in marks else want_from
        end = min(last + timedelta(days=1), today + timedelta(days=1))
        if start > end:
            continue
        n, done = _fetch_span(icao, start, end)
        total += n
        if done:
            marks[icao] = min(done, today - timedelta(days=1)).isoformat()
        log(f"metar: {icao} through {marks.get(icao)}")
    return total
