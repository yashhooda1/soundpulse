"""Merge two copies of state/watermarks.json.

Used when two refresh runs both ingested from the same starting point (for
example a re-run of an old run) and both wrote watermarks. Every watermark
only ever moves forward, and each run's Bronze batch holds everything it
fetched up to its own watermark, so the newest value of each key loses
nothing: plays between the two marks are in one batch or the other, and the
staging models drop rows that both batches hold.
"""

from __future__ import annotations

# Apple Music has no play times, so its state is a snapshot of the recently
# played list plus when it was taken. Those two only make sense as a pair:
# take both from whichever run saw the list last.
SNAPSHOT_PAIRS = {"apple_recent_ids": "apple_recent_at"}


def _newer(a, b):
    """The later of two watermark values of the same kind."""
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        return merge_states(a, b)
    if isinstance(a, list) and isinstance(b, list):
        return sorted(set(a) | set(b))           # e.g. stations already repaired
    if isinstance(a, bool) or isinstance(b, bool):
        return a or b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return max(a, b)
    if isinstance(a, str) and isinstance(b, str):
        return max(a, b)                            # ISO dates and timestamps sort as text
    return a


def merge_states(ours: dict, theirs: dict) -> dict:
    merged = {}
    for key in sorted(set(ours) | set(theirs)):
        merged[key] = _newer(ours.get(key), theirs.get(key))
    for ids, at in SNAPSHOT_PAIRS.items():
        if ids in ours or ids in theirs:
            side = ours if (ours.get(at) or "") >= (theirs.get(at) or "") else theirs
            for k in (ids, at):
                if k in side:
                    merged[k] = side[k]
    return merged
