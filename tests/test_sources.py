from soundpulse.enrich.metar import parse_csv
from soundpulse.sources import apple_music, lastfm, spotify_export, spotify_api


def test_spotify_extended_strips_pii_and_skips_podcasts():
    rec = {"ts": "2026-09-01T12:00:00Z", "ms_played": 200000, "ip_addr": "1.2.3.4",
           "master_metadata_track_name": "Song", "master_metadata_album_artist_name": "A",
           "spotify_track_uri": "spotify:track:1", "conn_country": "US"}
    rec.update(platform="iOS 26.1 (iPhone17,1)", offline_timestamp=1756728000, incognito_mode=False,
               user_agent_decrypted="ua", reason_start="trackdone")
    row = spotify_export.normalize(rec)
    assert row["played_at_kind"] == "end" and "ip_addr" not in row["raw"]
    # The repo is public: no device, country or offline/incognito flags, even in raw.
    assert row.get("platform") is None and row.get("conn_country") is None
    assert set(row["raw"]) <= set(spotify_export.KEEP_RAW) and row["raw"]["reason_start"] == "trackdone"
    assert spotify_export.normalize({"ts": "2026-09-01T12:00:00Z", "episode_name": "pod"}) is None
    assert spotify_export.normalize({**rec, "incognito_mode": True}) is None


def test_spotify_account_data_format():
    row = spotify_export.normalize({"endTime": "2024-03-01 18:22", "artistName": "A", "trackName": "T", "msPlayed": 1000})
    assert row["played_at_utc"] == "2024-03-01 18:22:00"


def test_spotify_recent_played():
    item = {"played_at": "2026-12-01T10:00:00.123Z",
            "track": {"id": "x", "name": "T", "uri": "spotify:track:x", "duration_ms": 180000,
                      "artists": [{"name": "A"}, {"name": "B"}], "album": {"name": "Al"}, "external_ids": {"isrc": "US1"}}}
    row = spotify_api.normalize_recent(item)
    assert row["artist_name"] == "A" and row["isrc"] == "US1" and row["ms_estimated"]


def test_lastfm_skips_now_playing_and_uses_start_time():
    assert lastfm.normalize({"name": "x", "artist": {"#text": "a"}, "@attr": {"nowplaying": "true"}}) is None
    row = lastfm.normalize({"name": "x", "artist": {"#text": "a"}, "album": {"#text": ""}, "date": {"uts": "1767225600"}})
    assert row["played_at_kind"] == "start" and row["played_at_utc"] == "2026-01-01 00:00:00"


def test_apple_recent_diff():
    assert apple_music.diff_new([], ["a", "b"]) == []                 # first run only seeds
    assert apple_music.diff_new(["c", "d"], ["a", "b", "c", "d"]) == [0, 1]
    assert apple_music.diff_new(["c"], ["c", "d"]) == []
    assert apple_music.diff_new(["z"], ["a", "b"]) == [0, 1]           # more plays than a page


def test_apple_daily_tracks_spreads_hours():
    rows = apple_music.normalize_daily({"Track Description": "Artist - Song - Live", "Date Played": "20260115",
                                        "Hours": "9, 21", "Play Count": "3", "Play Duration Milliseconds": "600000",
                                        "Skip Count": "0", "Country": "USA"})
    assert [r["played_at_utc"][11:13] for r in rows] == ["09", "21", "09"]
    assert rows[0]["artist_name"] == "Artist" and rows[0]["track_name"] == "Song - Live"
    assert rows[0]["ms_played"] == 200000


def test_apple_play_activity():
    row = apple_music.normalize_activity({"Event Type": "PLAY_END", "Song Name": "S", "Album Name": "Al",
                                          "Event End Timestamp": "2025-05-01T10:00:00.000Z",
                                          "Play Duration Milliseconds": "15000",
                                          "End Reason Type": "TRACK_SKIPPED_FORWARDS"})
    assert row["skipped"] and row["played_at_kind"] == "end"


def test_metar_parse():
    rows = parse_csv("station,valid,tmpf,dwpf,sknt,p01i,skyc1,wxcodes,metar\n"
                     "SGR,2026-09-01 12:53,88.0,70.0,8,0.0,FEW,null,KSGR ...\n", "KSGR")
    assert rows[0]["obs_utc"] == "2026-09-01 12:53:00" and rows[0]["wxcodes"] is None and rows[0]["sky"] == "FEW"


def test_musicbrainz_picks_exact_name_and_ranks_genres():
    from soundpulse.enrich import musicbrainz
    results = [{"id": "x", "name": "Drake Bell", "score": 100},
               {"id": "y", "name": "Drake", "score": 98},
               {"id": "z", "name": "drake", "score": 60}]
    assert musicbrainz.pick_artist("Drake", results)["id"] == "y"
    assert musicbrainz.pick_artist("Nobody", results) is None
    assert musicbrainz.pick_artist("Drake", [{"id": "z", "name": "Drake", "score": 60}]) is None
    full = {"genres": [{"name": "Pop Rap", "count": 3}, {"name": "hip hop", "count": 9}, {"name": "trap", "count": 0}],
            "tags": [{"name": "seen live", "count": 50}]}
    rows = musicbrainz.genre_rows("Drake", full)
    assert [(r["tag"], r["tag_rank"]) for r in rows] == [("hip hop", 1), ("pop rap", 2)]
    # Free-form tags are anyone's to write, so they never become a public genre.
    assert musicbrainz.genre_rows("A", {"genres": [], "tags": [{"name": "shoegaze", "count": 2}]}) == []
    assert musicbrainz.genre_rows("A", {}) == []


def test_musicbrainz_ingest_writes_tags_and_misses(monkeypatch):
    from soundpulse.enrich import musicbrainz
    calls, written = [], {}

    def fake_http(url, params=None, **_):
        calls.append(url)
        if url.endswith("/artist"):
            name = params["query"].split('"')[1]
            return {"artists": [{"id": "id-" + name, "name": name, "score": 100}] if name == "Daft Punk" else []}
        return {"genres": [{"name": "french house", "count": 4}]}

    monkeypatch.setattr(musicbrainz, "http", fake_http)
    monkeypatch.setattr(musicbrainz, "PAUSE_S", 0)
    monkeypatch.setattr(musicbrainz, "known_tag_artists", lambda: {"kendrick lamar"})
    monkeypatch.setattr(musicbrainz, "write_bronze", lambda ds, src, rows, cols: written.update(ds=ds, src=src, rows=rows))
    assert musicbrainz.ingest_tags(["Kendrick Lamar", "Daft Punk", "Unknown Act"]) == 2
    assert written["ds"] == "artist_tags" and written["src"] == "musicbrainz"
    assert [(r["artist_name"], r["tag"]) for r in written["rows"]] == [("Daft Punk", "french house"), ("Unknown Act", None)]
    assert len(calls) == 3   # two searches, one lookup; Kendrick already tagged


def test_musicbrainz_stops_when_busy_or_out_of_time(monkeypatch):
    from soundpulse.enrich import musicbrainz
    written = {}

    def busy(url, params=None, **_):
        raise RuntimeError("gave up: HTTP Error 503")

    monkeypatch.setattr(musicbrainz, "PAUSE_S", 0)
    monkeypatch.setattr(musicbrainz, "known_tag_artists", lambda: set())
    monkeypatch.setattr(musicbrainz, "write_bronze", lambda ds, src, rows, cols: written.update(rows=rows))
    monkeypatch.setattr(musicbrainz, "http", busy)
    # One refusal ends the run, and nobody is stored as a miss, so they're retried later.
    assert musicbrainz.ingest_tags(["A", "B", "C"]) == 0 and written["rows"] == []
    monkeypatch.setattr(musicbrainz, "http", lambda url, params=None, **_: {"artists": []})
    assert musicbrainz.ingest_tags(["A", "B"], budget_s=-1) == 0


def test_genre_candidates_are_recent_plays_unless_backfilling(tmp_path, monkeypatch):
    import importlib.util
    from datetime import timedelta
    from soundpulse.common import iso, utcnow, write_bronze
    import soundpulse.common as common
    monkeypatch.setattr(common, "BRONZE", tmp_path)
    now = utcnow()
    write_bronze("plays", "spotify_api", [
        {"source": "spotify_api", "played_at_utc": iso(now - timedelta(days=d)).replace("T", " ")[:19], "artist_name": a}
        for a, d in [("New", 1), ("New", 2), ("Old", 400)]])
    spec = importlib.util.spec_from_file_location("ingest_script", common.ROOT / "scripts" / "ingest.py")
    ingest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ingest)
    monkeypatch.setattr(ingest, "BRONZE", tmp_path)
    assert ingest.artists_needing_tags() == ["New"]
    assert ingest.artists_needing_tags(None) == ["New", "Old"]


def test_metar_backfills_before_bronze_and_stops_at_last_play(monkeypatch):
    from datetime import date
    from soundpulse.enrich import metar
    calls = []
    monkeypatch.setattr(metar, "fetch", lambda icao, lo, hi: calls.append((icao, lo, hi)) or [])
    monkeypatch.setattr(metar, "write_bronze", lambda *a, **k: None)
    monkeypatch.setattr(metar, "earliest_in_bronze", lambda icao: date(2026, 12, 10))
    monkeypatch.setattr(metar, "days_in_bronze", lambda icao, days: set(days))
    state = {"metar_through": {"KSGR": "2026-12-17"}}
    metar.ingest(state, {"KSGR": (date(2024, 6, 1), date(2026, 12, 17)),
                         "KDAL": (date(2023, 11, 1), date(2024, 5, 31))})
    # A past home airport is fetched only up to its last play date. IEM's end
    # date is exclusive, so each request ends the day after the span it wants.
    assert [c for c in calls if c[0] == "KDAL"] == [("KDAL", date(2023, 10, 31), date(2024, 1, 1)),
                                                    ("KDAL", date(2024, 1, 1), date(2024, 6, 1))]
    assert state["metar_through"]["KDAL"] == "2024-05-31"
    # The gap before what Bronze holds is fetched newest year first, so a
    # failure part way still leaves one unbroken range.
    assert [c for c in calls if c[0] == "KSGR"][:3] == [("KSGR", date(2026, 1, 1), date(2026, 12, 10)),
                                                         ("KSGR", date(2025, 1, 1), date(2026, 1, 1)),
                                                         ("KSGR", date(2024, 5, 31), date(2025, 1, 1))]


def test_metar_year_split_keeps_new_years_eve():
    # IEM's end date is exclusive: a year's request has to end on Jan 1.
    from datetime import date
    from soundpulse.enrich.metar import _year_chunks
    assert _year_chunks(date(2026, 12, 30), date(2027, 1, 3)) == [
        (date(2026, 12, 30), date(2027, 1, 1)), (date(2027, 1, 1), date(2027, 1, 3))]
    assert _year_chunks(date(2026, 12, 31), date(2027, 1, 1)) == [(date(2026, 12, 31), date(2027, 1, 1))]
    assert _year_chunks(date(2027, 1, 1), date(2027, 1, 1)) == []


def test_metar_rollover_run_fetches_dec31_and_advances(monkeypatch):
    from datetime import date
    from soundpulse.enrich import metar
    asked = []
    monkeypatch.setattr(metar, "fetch", lambda icao, lo, hi: asked.append((lo, hi)) or [])
    monkeypatch.setattr(metar, "write_bronze", lambda *a, **k: None)
    total, done = metar._fetch_span("KSGR", date(2026, 12, 31), date(2027, 1, 2))
    assert asked == [(date(2026, 12, 31), date(2027, 1, 1)), (date(2027, 1, 1), date(2027, 1, 2))]
    assert done == date(2027, 1, 1)


def test_metar_repairs_missing_new_years_eves_once(monkeypatch):
    from datetime import date
    from soundpulse.enrich import metar
    asked = []
    monkeypatch.setattr(metar, "fetch", lambda icao, lo, hi: asked.append((lo, hi)) or [])
    monkeypatch.setattr(metar, "write_bronze", lambda *a, **k: None)
    monkeypatch.setattr(metar, "days_in_bronze", lambda icao, days: {date(2024, 12, 31)})
    monkeypatch.setattr(metar, "earliest_in_bronze", lambda icao: date(2023, 6, 1))
    state = {"metar_through": {"KSGR": "2026-12-20"}}
    metar.ingest(state, {"KSGR": (date(2023, 6, 2), date(2026, 12, 20))})
    assert (date(2023, 12, 31), date(2024, 1, 1)) in asked
    assert (date(2025, 12, 31), date(2026, 1, 1)) in asked
    assert (date(2024, 12, 31), date(2025, 1, 1)) not in asked
    assert state["metar_dec31_repaired"] == ["KSGR"]
    asked.clear()
    metar.ingest(state, {"KSGR": (date(2023, 6, 2), date(2026, 12, 20))})
    assert not any(lo.month == 12 and lo.day == 31 for lo, _ in asked)
