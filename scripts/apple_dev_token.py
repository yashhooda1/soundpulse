"""Print a MusicKit developer token (valid 6 months) for tools/apple-auth.html.

    APPLE_MUSIC_TEAM_ID=... APPLE_MUSIC_KEY_ID=... \
    APPLE_MUSIC_PRIVATE_KEY="$(cat AuthKey_XXXX.p8)" python scripts/apple_dev_token.py

The pipeline mints its own short-lived developer token every run from the
same three secrets; this long-lived one is only for the browser step.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from soundpulse.sources.apple_music import developer_token  # noqa: E402

print(developer_token(ttl_s=180 * 24 * 3600))
