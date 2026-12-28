from soundpulse.state_merge import merge_states


def test_newest_watermark_wins_per_key():
    ours = {"spotify_api_after_ms": 1798480799260, "spotify_top_snapshot": "2026-12-28",
            "metar_through": {"KSGR": "2026-12-27", "KAUS": "2026-11-24"},
            "metar_dec31_repaired": ["KAUS", "KSGR"], "strava_after_epoch": 100}
    theirs = {"spotify_api_after_ms": 1798480000000, "spotify_top_snapshot": "2026-12-27",
              "metar_through": {"KSGR": "2026-12-28", "KDAL": "2024-06-01"},
              "metar_dec31_repaired": ["KDAL", "KSGR"], "lastfm_from_uts": 5}
    m = merge_states(ours, theirs)
    assert m["spotify_api_after_ms"] == 1798480799260
    assert m["spotify_top_snapshot"] == "2026-12-28"
    assert m["metar_through"] == {"KAUS": "2026-11-24", "KDAL": "2024-06-01", "KSGR": "2026-12-28"}
    assert m["metar_dec31_repaired"] == ["KAUS", "KDAL", "KSGR"]
    assert m["strava_after_epoch"] == 100 and m["lastfm_from_uts"] == 5
    assert merge_states(theirs, ours) == m          # order doesn't matter


def test_apple_snapshot_kept_as_a_pair():
    older = {"apple_recent_ids": ["a", "b"], "apple_recent_at": "2026-12-28T17:00:00+00:00"}
    newer = {"apple_recent_ids": ["c", "a"], "apple_recent_at": "2026-12-28T18:00:00+00:00"}
    for m in (merge_states(older, newer), merge_states(newer, older)):
        assert m["apple_recent_ids"] == ["c", "a"] and m["apple_recent_at"] == newer["apple_recent_at"]
