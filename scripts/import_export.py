"""Backfill Bronze from a privacy export you downloaded.

    python scripts/import_export.py spotify ~/Downloads/my_spotify_data.zip
    python scripts/import_export.py apple   ~/Downloads/Apple_Media_Services.zip

Accepts the zip, the unzipped folder, or a single JSON/CSV. The raw export
is never committed (exports/ is gitignored); only the cleaned Bronze parquet
is, with IP addresses and user agents already stripped.

Re-importing the same export is safe: Silver dedupes on source_play_id.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from soundpulse.sources import apple_music, spotify_export  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["spotify", "apple"])
    ap.add_argument("path", type=Path)
    a = ap.parse_args()
    if not a.path.exists():
        sys.exit(f"not found: {a.path}")
    n = spotify_export.ingest(a.path) if a.kind == "spotify" else apple_music.ingest_export(a.path)
    print(f"\n{n} plays staged in data/bronze/plays. Next: python scripts/build.py")
