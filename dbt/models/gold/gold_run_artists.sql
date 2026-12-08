-- Who soundtracks the runs, and the average pace of runs where they were
-- the most-played artist. Correlation, not cause: easy days and race days
-- have different playlists. Only artists that led 3+ runs are ranked.
with rm as (select * from {{ ref('gold_run_music') }} where tracks_played > 0),
plays as (select * from {{ ref('silver_play_context') }} where during_run and is_stream)
select a.artist_name, a.run_plays, a.runs, a.minutes,
       l.runs_led, l.avg_pace_s_per_mi,
       row_number() over (order by a.run_plays desc) as rank
from (
    select arg_max(artist_name, played_end_utc) as artist_name, artist_key,
        count(*) as run_plays, count(distinct run_activity_id) as runs, round(sum(ms_played) / 60000.0) as minutes
    from plays group by artist_key
) a
left join (
    select {{ match_key('top_artist') }} as artist_key, count(*) as runs_led, round(avg(pace_s_per_mi)) as avg_pace_s_per_mi
    from rm group by 1 having count(*) >= 3
) l using (artist_key)
qualify rank <= 15
