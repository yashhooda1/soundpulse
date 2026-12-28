"""Print the merge of two watermarks files: newest value of every key.

    python scripts/merge_state.py OURS.json THEIRS.json > merged.json
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from soundpulse.state_merge import merge_states  # noqa: E402

if __name__ == "__main__":
    ours, theirs = (json.loads(Path(p).read_text()) for p in sys.argv[1:3])
    print(json.dumps(merge_states(ours, theirs), indent=2, sort_keys=True))
