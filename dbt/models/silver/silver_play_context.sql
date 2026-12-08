-- Each listen joined to what was going on: a Strava run, the weather at the
-- home (or trip) airport, and its listening session.
with plays as (
    select * from {{ ref('silver_plays') }}
),
station as (
    -- Highest-priority station range covering the play's local date.
    -- Plays from a non-US connection get no station (we don't know where).
    select distinct on (p.play_id) p.play_id, s.icao, s.label as station_label
    from plays p
    join {{ ref('stg_home_stations') }} s
      on p.local_date between s.date_from and s.date_to
    where coalesce(p.conn_country, 'US') = 'US' or s.priority = 0
    order by p.play_id, s.priority
),
wx as (
    -- Latest observation at or before the end of the play, if it's fresh
    -- (routine METARs are hourly; allow one missed report).
    select st.play_id, st.icao, st.station_label,
           w.condition, w.temp_f, w.temp_band, w.wxcodes, w.obs_utc
    from station st
    join plays p using (play_id)
    asof left join {{ ref('stg_weather_hourly') }} w
        on w.icao = st.icao and w.obs_utc <= p.played_end_utc
),
runs as (
    -- A play counts toward a run if any of it overlaps the run's elapsed time.
    select distinct on (p.play_id) p.play_id, r.activity_id, r.name as run_name,
           r.distance_mi, r.pace_s_per_mi
    from plays p
    join {{ ref('stg_strava_runs') }} r
      on p.played_start_utc < r.end_utc and p.played_end_utc > r.start_utc
    order by p.play_id, r.start_utc
),
sessions as (
    select play_id,
        sum(new_session) over (order by played_end_utc, play_id rows unbounded preceding) as session_id
    from (
        select play_id, played_end_utc,
            case when played_start_utc - lag(played_end_utc) over (order by played_end_utc, play_id)
                      <= to_minutes({{ var('session_gap_min') }}) then 0 else 1 end as new_session
        from plays
    )
)
select
    p.*,
    s.session_id,
    r.activity_id                                       as run_activity_id,
    r.run_name,
    r.distance_mi                                       as run_distance_mi,
    r.pace_s_per_mi                                     as run_pace_s_per_mi,
    r.activity_id is not null                           as during_run,
    w.icao                                              as weather_icao,
    w.station_label,
    case when w.obs_utc >= p.played_end_utc - interval 2 hour then w.condition end as weather_condition,
    case when w.obs_utc >= p.played_end_utc - interval 2 hour then w.temp_f end    as temp_f,
    case when w.obs_utc >= p.played_end_utc - interval 2 hour then w.temp_band end as temp_band,
    g.genre,
    g.genre_source
from plays p
left join sessions s using (play_id)
left join runs r using (play_id)
left join wx w using (play_id)
left join {{ ref('stg_artist_tags') }} g on g.artist_key = p.artist_key
