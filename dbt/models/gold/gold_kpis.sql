with p as (select * from {{ ref('silver_play_context') }}),
days as (select distinct local_date from p where is_stream),
streaks as (
    select min(local_date) as start_date, max(local_date) as end_date, count(*) as days
    from (select local_date, local_date - to_days(row_number() over (order by local_date)::int) as grp from days)
    group by grp
)
select
    (select count(*) from p)                                                   as total_plays,
    (select count(*) from p where is_stream)                                   as streams,
    (select round(sum(ms_played) / 3600000.0, 1) from p where is_stream)       as hours,
    (select count(distinct artist_key) from p where is_stream)                 as artists,
    (select count(distinct artist_key || '|' || track_key) from p where is_stream) as tracks,
    (select round(avg(is_skip::int) * 100, 1) from p)                          as skip_rate_pct,
    (select min(local_date) from p)                                            as first_play,
    (select max(local_date) from p)                                            as data_through,
    (select max(played_end_utc) from p)                                        as last_play_utc,
    (select count(*) from days)                                                as listening_days,
    (select max(days) from streaks)                                            as longest_streak_days,
    (select arg_max(start_date, days) from streaks)                            as longest_streak_start,
    (select coalesce(max(days) filter (where end_date = (select max(local_date) from days)), 0) from streaks) as current_streak_days,
    (select count(*) from {{ ref('silver_sessions') }})                        as sessions,
    (select round(median(minutes), 1) from {{ ref('silver_sessions') }})       as median_session_min,
    (select round(avg(exact_time::int) * 100, 1) from p)                       as exact_time_pct,
    (select round(avg(ms_estimated::int) * 100, 1) from p)                     as estimated_duration_pct
