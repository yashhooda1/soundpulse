"""Compact Bronze: merge each dataset/source folder's small hourly batches
into one parquet file once it passes a threshold.

Hourly ingestion writes ~24 tiny files a day per source. Compaction keeps
Bronze append-only in meaning (no row is changed or dropped) while keeping
the file count, and git history, sane.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb  # noqa: E402

from soundpulse.common import BRONZE, utcnow  # noqa: E402

THRESHOLD = 48


def compact(folder: Path) -> int:
    files = sorted(p for p in folder.glob("*.parquet") if p.name != "_schema.parquet")
    if len(files) < THRESHOLD:
        return 0
    out = folder / f"compacted-{utcnow():%Y%m%dT%H%M%S}.parquet"
    tmp = out.with_suffix(".tmp")
    con = duckdb.connect()
    try:
        listing = ", ".join(f"'{f}'" for f in files)
        before = con.execute(f"SELECT count(*) FROM read_parquet([{listing}], union_by_name=true)").fetchone()[0]
        con.execute(f"COPY (SELECT * FROM read_parquet([{listing}], union_by_name=true)) "
                    f"TO '{tmp}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        after = con.execute(f"SELECT count(*) FROM read_parquet('{tmp}')").fetchone()[0]
    finally:
        con.close()
    if before != after:
        tmp.unlink()
        raise SystemExit(f"row count mismatch compacting {folder}: {before} → {after}")
    tmp.rename(out)
    for f in files:
        f.unlink()
    print(f"compacted {len(files)} files ({before} rows) in {folder.relative_to(BRONZE)}")
    return len(files)


if __name__ == "__main__":
    for d in sorted({p.parent for p in BRONZE.rglob("*.parquet")}):
        compact(d)
