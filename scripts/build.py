"""Bronze → Silver → Gold with dbt, then Gold → public_data_music_gold.json.

    python scripts/build.py

Steps:
  1. Make sure every Bronze dataset has at least a schema-only parquet, so
     dbt never globs an empty folder (a fresh repo has no Strava runs yet).
  2. dbt build — runs every model and every schema test, in DAG order.
  3. Export the Gold tables, row counts and test results to JSON for the site.

The export refuses to write if Silver has no plays: the site should keep the
last good file rather than receive an empty one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb  # noqa: E402

from soundpulse.common import BRONZE, PLAY_COLUMNS, ROOT, load_state  # noqa: E402
from soundpulse.enrich.metar import WX_COLUMNS  # noqa: E402
from soundpulse.enrich.strava import RUN_COLUMNS  # noqa: E402
from soundpulse.sources.lastfm import TAG_COLUMNS  # noqa: E402
from soundpulse.sources.spotify_api import TOP_COLUMNS  # noqa: E402

DBT_DIR = ROOT / "dbt"
WAREHOUSE = ROOT / "soundpulse.duckdb"
OUT = ROOT / "public_data_music_gold.json"
SCHEMA_VERSION = 1

DATASETS = {"plays": PLAY_COLUMNS, "strava_runs": RUN_COLUMNS, "weather_hourly": WX_COLUMNS,
            "artist_tags": TAG_COLUMNS, "spotify_top": TOP_COLUMNS}


def ensure_bronze_schemas() -> None:
    con = duckdb.connect()
    try:
        for ds, cols in DATASETS.items():
            d = BRONZE / ds
            if any(d.rglob("*.parquet")):
                continue
            d.mkdir(parents=True, exist_ok=True)
            select = ", ".join(f"NULL::{t} AS {c}" for c, t in cols.items())
            con.execute(f"COPY (SELECT {select} LIMIT 0) TO '{d / '_schema.parquet'}' (FORMAT PARQUET)")
    finally:
        con.close()


def run_dbt() -> dict:
    cmd = ["dbt", "build", "--profiles-dir", ".", "--project-dir", "."]
    print("$", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=DBT_DIR)
    results = json.loads((DBT_DIR / "target" / "run_results.json").read_text())
    tests = [r for r in results["results"] if r["unique_id"].startswith("test.")]
    models = [r for r in results["results"] if r["unique_id"].startswith("model.")]
    summary = {
        "models": len(models),
        "models_ok": sum(r["status"] == "success" for r in models),
        "tests": len(tests),
        "tests_passed": sum(r["status"] == "pass" for r in tests),
        "tests_failed": [r["unique_id"].split(".")[2] for r in tests if r["status"] in ("fail", "error")],
        "elapsed_s": round(results.get("elapsed_time", 0), 1),
    }
    if proc.returncode != 0:
        print(f"::error title=dbt build failed::{summary}")
        sys.exit(proc.returncode)
    return summary


def _clean(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z") if v.tzinfo is None else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def rows(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [{n: _clean(v) for n, v in zip(names, r)} for r in cur.fetchall()]


def export(dbt_summary: dict) -> dict:
    # Staging views hold paths relative to dbt/, so query from there.
    os.chdir(DBT_DIR)
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    try:
        kpis = rows(con, "select * from gold.gold_kpis")[0]
        kpis.pop("last_play_utc", None)   # exact time of my latest play; the site uses data_through
        if not kpis["total_plays"]:
            print("::warning title=No plays yet::Silver is empty — not overwriting the gold JSON. "
                  "Import an export or configure a source.")
            sys.exit(0)

        def by_window(table, order="rank"):
            out = {}
            for r in rows(con, f"select * from gold.{table} order by time_window, {order}"):
                out.setdefault(r.pop("time_window"), []).append(r)
            return out

        # Strip the local-time column for JSON; the site formats from UTC.
        recent = rows(con, "select * exclude (played_end_local) from gold.gold_recent")
        daily = rows(con, "select * from gold.gold_daily order by date")
        state = load_state()
        doc = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "timezone": "America/Chicago",
            "kpis": kpis,
            "top_artists": by_window("gold_top_artists"),
            "top_tracks": by_window("gold_top_tracks"),
            "genres": by_window("gold_genres"),
            "heatmap": rows(con, "select * from gold.gold_heatmap order by dow, hour"),
            # Last 400 days at daily grain for the calendar; monthly for the long view.
            "daily": daily[-400:],
            "monthly": rows(con, "select * from gold.gold_monthly order by month"),
            "recent": recent,
            "running": {
                "summary": rows(con, """
                    select count(*) as runs,
                           count(*) filter (where tracks_played > 0) as runs_with_music,
                           round(100.0 * count(*) filter (where tracks_played > 0) / nullif(count(*), 0), 1) as pct_with_music,
                           round(sum(music_minutes)) as music_minutes,
                           round(avg(music_minutes) filter (where tracks_played > 0), 1) as avg_minutes_per_run
                    from gold.gold_run_music
                    where run_date >= (select first_play from gold.gold_kpis)""")[0],
                "artists": rows(con, "select * from gold.gold_run_artists order by rank"),
                "tracks": rows(con, """
                    select arg_max(track_name, played_end_utc) as track_name, arg_max(artist_name, played_end_utc) as artist_name,
                           count(*) as plays, count(distinct run_activity_id) as runs
                    from silver.silver_play_context where during_run and is_stream
                    group by artist_key, track_key order by plays desc limit 10"""),
                "recent_runs": rows(con, """
                    select * from gold.gold_run_music where tracks_played > 0
                    order by run_date desc limit 8"""),
            },
            "weather": {
                "conditions": rows(con, "select * exclude (dimension) from gold.gold_weather_music where dimension = 'condition' order by minutes desc"),
                "temperature": rows(con, "select bucket, minutes, share_pct, top_artist from gold.gold_weather_music where dimension = 'temperature' order by bucket"),
                "coverage_pct": rows(con, "select round(100.0 * avg((weather_condition is not null)::int), 1) as v from silver.silver_play_context where is_stream")[0]["v"],
                "stations": rows(con, "select icao, label, date_from, date_to from staging.stg_home_stations order by priority desc, date_from"),
            },
            "sources": rows(con, "select * from gold.gold_source_mix order by kept desc"),
            "pipeline": {
                "layers": rows(con, "select * from gold.gold_pipeline"),
                "dbt": dbt_summary,
                # Date-level watermarks only: the play and run watermarks are exact
                # timestamps of my latest listen and run, which the public file shouldn't carry.
                "watermarks": {k: v for k, v in state.items() if k in ("metar_through", "spotify_top_snapshot")},
                "bronze_files": sum(1 for _ in BRONZE.rglob("*.parquet")),
                "stack": ["Python ingestion", "Parquet Bronze (append-only)", "DuckDB", "dbt-duckdb Silver/Gold",
                          "GitHub Actions cron", "Vercel serverless API"],
            },
        }
    finally:
        con.close()
    OUT.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False))
    print(f"wrote {OUT.name}: {OUT.stat().st_size // 1024} KB, {kpis['total_plays']} plays through {kpis['data_through']}")
    return doc


if __name__ == "__main__":
    ensure_bronze_schemas()
    if WAREHOUSE.exists():
        WAREHOUSE.unlink()   # rebuilt from Bronze every run; Bronze is the source of truth
    export(run_dbt())
