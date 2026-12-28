# SoundPulse

A personal music data platform. It pulls my listening history from four sources, dedupes it into one table of listens, joins each one to my Strava runs and the hourly METAR at my home airport, and publishes the analytics to [yashhooda.ai/#music](https://www.yashhooda.ai/#music).

Same pattern as [ClimatePulse](https://github.com/yashhooda1/climatepulse) and [METAR Stream](https://github.com/yashhooda1/metar-stream): a GitHub Actions cron writes a Gold JSON, and the site serves it from a Vercel function.

```
 Spotify privacy export ─┐
 Spotify Web API ────────┤                       ┌─ Strava runs ─────┐
 Last.fm scrobbles ──────┼─▶ Bronze (Parquet) ───┼─ METAR archive ───┼─▶ Silver ─▶ Gold ─▶ public_data_music_gold.json ─▶ yashhooda.ai
 Apple Music export ─────┤   append-only,        └─ Last.fm tags ────┘   (dbt-duckdb, tested)
 Apple Music API ────────┘   one batch per run
```

## Layers

| Layer | What's in it | Where |
|---|---|---|
| **Bronze** | Every play exactly as each source reported it, plus runs, hourly METARs and artist tags. Append-only Parquet, one file per ingest batch. This repo is public, so export rows keep only what the pipeline uses: IP address, user agent, device and connection country are dropped before anything is written. | `data/bronze/` |
| **Silver** | `silver_plays`: one row per listen across all sources, timestamps normalised to play end, cross-source duplicates removed. `silver_play_context`: each listen joined to a Strava run, the METAR in force at that moment, its listening session and the artist's genre. | `dbt/models/silver/` |
| **Gold** | Top artists and tracks (4 weeks, 6 months, 1 year, all time), weekday × hour heatmap, streaks, genre mix, music × running, music × weather, source mix, pipeline row counts. | `dbt/models/gold/` |

`dbt build` runs every model and its schema tests in order. The export refuses to overwrite the site's data if Silver comes back empty.

## The interesting parts

- **Cross-source dedupe.** If Spotify scrobbles to Last.fm, every listen arrives twice, with different timestamps: Spotify stamps the end of the play and Last.fm the start. Silver moves everything to end time, matches titles on a normalised key (so `Fix You - Remastered 2021` matches `Fix You`), and keeps the most precise source when two plays of the same track land within 5 minutes of each other. `gold_source_mix` shows how many rows each source sent in and how many it kept, so you can see the dedupe working.
- **Honest approximations.** Last.fm and the Apple Music API don't report time listened, and the Apple Music recent-tracks endpoint has no play timestamps at all. Those plays carry `ms_estimated` and `played_at_kind = 'first_seen'` through to Gold, and the site shows what share of plays have estimated values.
- **Weather join.** `config/home_stations.json` maps date ranges to my home airport at the time (KSGR, KAUS, KDAL), plus optional trip overrides. Each play gets the METAR in force when it ended (DuckDB `ASOF JOIN`, at most 2 hours old). Plays from a non-US connection get no weather rather than the wrong weather.
- **Run join.** A play counts toward a run when any part of it overlaps the run's elapsed time on Strava.

## Running it

```bash
pip install -r requirements.txt

# Backfill from privacy exports (raw files stay out of git; only cleaned Bronze is committed)
python scripts/import_export.py spotify ~/Downloads/my_spotify_data.zip
python scripts/import_export.py apple   ~/Downloads/Apple_Media_Services.zip

python scripts/ingest.py     # every API source whose credentials are set
python scripts/build.py      # dbt build → public_data_music_gold.json
python -m pytest -q          # full pipeline on synthetic fixtures in a scratch folder
```

## Sources and secrets

Each source turns itself off when its secrets aren't set. Add them under repo **Settings → Secrets and variables → Actions**.

| Source | Secrets | Notes |
|---|---|---|
| Spotify export | none | Request **Extended streaming history** at spotify.com/account/privacy. It can take up to 30 days to arrive. Music plays only: podcasts, audiobooks, private-session plays and the video files are skipped. Re-importing a newer export is safe. |
| Spotify API | `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REFRESH_TOKEN` | Since Feb 2026, Development Mode apps need Premium on the owner account. Add redirect URI `http://127.0.0.1:8888/callback`, then run `scripts/spotify_auth.py` once. |
| Last.fm | `LASTFM_API_KEY`, `LASTFM_USER` | Scrobbles need both. The key alone turns on artist top tags as the first genre source. |
| MusicBrainz | none | Keyless genre fallback for every artist Last.fm didn't tag. Curated genres only, never free-form tags. Paced to one request a second. Hourly runs only look up artists played in the last 14 days, for at most 90 seconds; run the workflow by hand with **genre_backfill** ticked to tag artists from older history. |
| Apple Music export | none | privacy.apple.com → "Apple Media Services information". |
| Apple Music API | `APPLE_MUSIC_TEAM_ID`, `APPLE_MUSIC_KEY_ID`, `APPLE_MUSIC_PRIVATE_KEY`, `APPLE_MUSIC_USER_TOKEN` | Needs a MusicKit key from the Apple Developer Program. Run `scripts/apple_dev_token.py`, then `tools/apple-auth.html`, to get the user token. |
| Strava | `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET`, `STRAVA_REFRESH_TOKEN` | The same values the site uses. |
| METAR | none | Iowa Environmental Mesonet ASOS archive. |
| Site push | `YASHHOODA_PAT` | The same PAT ClimatePulse uses. |

## Schedule

`refresh.yml` runs hourly at :17. Spotify's recently-played endpoint only returns the last 50 plays, so each run has to pick up new plays before 50 more pile up. Bronze batches are compacted once a folder holds 48 files. The site only gets a commit when the listening data actually changed. Runs queue one at a time and always start from the newest `main`, even a re-run of an old run. If `main` still moves before a run pushes, `scripts/commit_refresh.sh` rebuilds on top of it (both runs' Bronze batches kept, newest watermarks, gold regenerated) instead of failing on a rebase conflict, and the push to the site repo is retried if another push lands first.

`keepalive.yml` runs every Monday and re-enables `refresh.yml` (and itself) through the GitHub API. GitHub turns off scheduled workflows in a public repo after 60 days with no activity, and this resets that clock without adding commits.
