"""Shared plumbing: HTTP with retries, Bronze parquet writer, watermark state.

Bronze is append-only. Every ingestion run writes one new parquet file per
dataset under data/bronze/<dataset>/source=<source>/, so a run is replayable
and a bad batch can be deleted without touching the rest. Silver dedupes.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import duckdb

# SOUNDPULSE_ROOT lets tests run the whole pipeline in a scratch folder.
ROOT = Path(os.getenv("SOUNDPULSE_ROOT") or Path(__file__).resolve().parent.parent)
BRONZE = ROOT / "data" / "bronze"
STATE_PATH = ROOT / "state" / "watermarks.json"
UA = "SoundPulse/1.0 (+https://www.yashhooda.ai/#music)"

# One column set for every play, whatever the source. Sources fill what they
# have and leave the rest null; `raw` keeps the original record (minus PII)
# so Silver can be rebuilt with new logic without re-pulling anything.
PLAY_COLUMNS = {
    "source": "VARCHAR",
    "source_play_id": "VARCHAR",
    "played_at_utc": "TIMESTAMP",       # see played_at_kind
    "played_at_kind": "VARCHAR",        # 'end' | 'start' | 'first_seen' | 'hour'
    "ms_played": "BIGINT",
    "ms_estimated": "BOOLEAN",
    "track_name": "VARCHAR",
    "artist_name": "VARCHAR",
    "album_name": "VARCHAR",
    "spotify_track_uri": "VARCHAR",
    "isrc": "VARCHAR",
    "skipped": "BOOLEAN",
    "reason_end": "VARCHAR",
    "shuffle": "BOOLEAN",
    "platform": "VARCHAR",
    "conn_country": "VARCHAR",
    "raw": "VARCHAR",
    "ingested_at": "TIMESTAMP",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0).isoformat(sep=" ")


def parse_ts(value) -> datetime | None:
    """Parse the timestamp shapes the sources use into aware UTC datetimes."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
    s = str(value).strip()
    if s.isdigit():
        return parse_ts(int(s))
    s = s.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            break
        except ValueError:
            continue
    else:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# ── HTTP ─────────────────────────────────────────────────────────────────────

def http(url: str, *, params: dict | None = None, headers: dict | None = None,
         data: dict | None = None, tries: int = 4, as_text: bool = False):
    """GET (or form POST when data is given) with backoff on 429/5xx."""
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    hdrs = {"User-Agent": UA, **(headers or {})}
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, data=body, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status == 204:
                    return None
                text = r.read().decode("utf-8", "replace")
                return text if as_text else json.loads(text)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or 2 ** (attempt + 1))
                time.sleep(min(wait, 60))
                continue
            detail = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"HTTP {e.code} for {url.split('?')[0]}: {detail}") from e
        except urllib.error.URLError as e:
            last = e
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"gave up on {url.split('?')[0]}: {last}")


# ── Watermarks ───────────────────────────────────────────────────────────────

def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


# ── Bronze writer ────────────────────────────────────────────────────────────

def write_bronze(dataset: str, source: str, rows: list[dict],
                 columns: dict[str, str] | None = None) -> Path | None:
    """Write rows as one parquet batch. Returns the path, or None if empty."""
    if not rows:
        return None
    columns = columns or PLAY_COLUMNS
    now = utcnow()
    out_dir = BRONZE / dataset / f"source={source}"
    out_dir.mkdir(parents=True, exist_ok=True)
    # uuid suffix: several batches can land in the same second (one per station).
    out = out_dir / f"batch-{now:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}.parquet"

    with tempfile.NamedTemporaryFile("w", suffix=".ndjson", delete=False) as f:
        for r in rows:
            rec = {c: r.get(c) for c in columns}
            if "ingested_at" in columns and rec.get("ingested_at") is None:
                rec["ingested_at"] = iso(now)
            if "raw" in columns and rec.get("raw") is not None and not isinstance(rec["raw"], str):
                rec["raw"] = json.dumps(rec["raw"], separators=(",", ":"), default=str)
            f.write(json.dumps(rec, default=str) + "\n")
        tmp = f.name

    cols = ", ".join(f"'{k}': '{v}'" for k, v in columns.items())
    con = duckdb.connect()
    try:
        con.execute(
            f"COPY (SELECT * FROM read_json('{tmp}', format='newline_delimited', "
            f"columns={{{cols}}}, timestampformat='%Y-%m-%d %H:%M:%S')) "
            f"TO '{out}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
    finally:
        con.close()
        os.unlink(tmp)
    return out


def log(msg: str) -> None:
    print(f"[{utcnow():%H:%M:%S}] {msg}", flush=True)
