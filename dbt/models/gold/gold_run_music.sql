-- Music × running. One row per Strava run, with what played during it.
with p as (select * from {{ ref('silver_play_context') }} where during_run and is_stream),
runs as (select * from {{ ref('stg_strava_runs') }})
select
    r.activity_id,
    r.name,
    ((r.start_utc at time zone 'UTC') at time zone '{{ var("timezone") }}')::date as run_date,
    round(r.distance_mi, 2)                         as distance_mi,
    round(r.pace_s_per_mi)                          as pace_s_per_mi,
    count(p.play_id)                                as tracks_played,
    round(coalesce(sum(p.ms_played), 0) / 60000.0, 1) as music_minutes,
    mode(p.artist_name)                             as top_artist,
    arg_min(p.track_name, p.played_end_utc)         as first_track,
    arg_max(p.track_name, p.played_end_utc)         as last_track
from runs r
left join p on p.run_activity_id = r.activity_id
group by all
