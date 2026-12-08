"""Historical METARs → Bronze hourly weather, for the music × weather join.

Source: Iowa Environmental Mesonet ASOS archive (free, no key), which keeps
the routine METARs for every US airport back decades. Same observations
METAR Stream ingests live; this is the archive side.

Fetched per station from the first play date that maps to it, then
incrementally from a per-station watermark. Silver classifies each
observation into a condition (rain / storm / clear / cloudy / fog …).
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

from ..common import http, iso, log, write_bronze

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


def ingest(state: dict, needs: dict[str, date]) -> int:
    """needs: icao → earliest local date we have plays for at that station."""
    marks = state.setdefault("metar_through", {})
    today = datetime.now(timezone.utc).date()
    total = 0
    for icao, first in sorted(needs.items()):
        start = date.fromisoformat(marks[icao]) + timedelta(days=1) if icao in marks else first - timedelta(days=1)
        if start > today:
            continue
        # One request per year keeps each response a few MB at most.
        cur = start
        while cur <= today:
            stop = min(date(cur.year, 12, 31), today + timedelta(days=1))
            try:
                rows = fetch(icao, cur, stop)
            except RuntimeError as e:
                log(f"metar: {icao} {cur}–{stop} failed: {e}")
                break
            write_bronze("weather_hourly", "iem", rows, WX_COLUMNS)
            total += len(rows)
            marks[icao] = min(stop, today - timedelta(days=1)).isoformat()
            cur = date(cur.year + 1, 1, 1)
        log(f"metar: {icao} through {marks.get(icao)}")
    return total
