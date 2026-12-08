-- One row per listen across all sources.
--
-- Cross-source dedupe: if you scrobble Spotify to Last.fm, or the Spotify
-- API window overlaps the export, the same listen shows up twice. A play is
-- dropped when a higher-priority source has the same track (by match key)
-- ending within dedupe_window_s of it. Priority favours the source with the
-- most precise timestamps and real listen durations.
with plays as (
    select *,
        case source
            when 'spotify_export' then 1
            when 'spotify_api'    then 2
            when 'apple_export'   then 3
            when 'lastfm'         then 4
            when 'apple_api'      then 5
            else 9
        end as source_priority
    from {{ ref('stg_plays') }}
),
deduped as (
    select p.*
    from plays p
    anti join plays q
        on  q.track_key = p.track_key
        and q.artist_key = p.artist_key
        and q.source_priority < p.source_priority
        and q.played_end_utc between p.played_end_utc - to_seconds({{ var('dedupe_window_s') }})
                                 and p.played_end_utc + to_seconds({{ var('dedupe_window_s') }})
)
select
    md5(source || '|' || source_play_id)                                         as play_id,
    source,
    played_at_kind,
    played_end_utc,
    played_end_utc - to_milliseconds(ms_played)                                  as played_start_utc,
    (played_end_utc at time zone 'UTC') at time zone '{{ var("timezone") }}'     as played_end_local,
    ((played_end_utc at time zone 'UTC') at time zone '{{ var("timezone") }}')::date as local_date,
    hour((played_end_utc at time zone 'UTC') at time zone '{{ var("timezone") }}')   as local_hour,
    isodow((played_end_utc at time zone 'UTC') at time zone '{{ var("timezone") }}') as local_dow,
    ms_played,
    ms_estimated,
    -- Spotify counts a stream at 30s. Skips under that still count as plays.
    ms_played >= 30000 and coalesce(skipped, false) = false                      as is_stream,
    coalesce(skipped, ms_played < 30000)                                         as is_skip,
    track_name,
    artist_name,
    album_name,
    track_key,
    artist_key,
    spotify_track_uri,
    shuffle,
    platform,
    conn_country,
    played_at_kind in ('end', 'start')                                           as exact_time
from deduped
