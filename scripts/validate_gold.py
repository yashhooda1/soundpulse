"""Sanity-check public_data_music_gold.json before it is committed or pushed."""

import datetime as dt
import json
from pathlib import Path

F = Path(__file__).resolve().parent.parent / "public_data_music_gold.json"

if not F.exists() or F.stat().st_size == 0:
    print("no gold yet — waiting for first plays")
    raise SystemExit(0)

d = json.loads(F.read_text())
k = d["kpis"]
assert d["schema_version"] == 1
assert k["total_plays"] > 0 and k["streams"] <= k["total_plays"]
assert set(d["top_artists"]) <= {"4w", "6m", "1y", "all"}
assert not d["pipeline"]["dbt"]["tests_failed"], d["pipeline"]["dbt"]
age = (dt.date.today() - dt.date.fromisoformat(k["data_through"])).days
if age > 3:
    print(f"::warning title=Stale listening data::newest play is {age} days old")
print(f"✅ {k['total_plays']} plays, {k['hours']} h, through {k['data_through']}")
