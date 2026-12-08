-- Every Bronze play, one row per (source, source_play_id). Bronze is
-- append-only, so a re-imported export or an overlapping API window shows
-- up as repeats here; keep the latest ingest of each.
with ranked as (
    select *,
        row_number() over (partition by source, source_play_id order by ingested_at desc) as rn
    from {{ bronze('plays') }}
    where track_name is not null and played_at_utc is not null
)
select
    source,
    source_play_id,
    played_at_kind,
    coalesce(ms_played, {{ var('default_play_ms') }})::bigint            as ms_played,
    coalesce(ms_estimated, false) or ms_played is null                    as ms_estimated,
    -- Sources disagree on which end of the play they stamp. Normalise to
    -- the end time, since that's what Spotify's own export uses.
    case played_at_kind
        when 'start' then played_at_utc + to_milliseconds(coalesce(ms_played, {{ var('default_play_ms') }}))
        else played_at_utc
    end                                                                   as played_end_utc,
    trim(track_name)                                                      as track_name,
    trim(artist_name)                                                     as artist_name,
    trim(album_name)                                                      as album_name,
    spotify_track_uri,
    isrc,
    skipped,
    reason_end,
    shuffle,
    platform,
    case upper(conn_country) when 'USA' then 'US' else upper(conn_country) end as conn_country,
    {{ match_key('track_name') }}                                         as track_key,
    {{ match_key('artist_name') }}                                        as artist_key,
    ingested_at
from ranked
where rn = 1
