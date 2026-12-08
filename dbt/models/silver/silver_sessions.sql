select
    session_id,
    min(played_start_utc)                               as started_utc,
    max(played_end_utc)                                 as ended_utc,
    min(local_date)                                     as local_date,
    count(*)                                            as plays,
    sum(ms_played) / 60000.0                            as minutes,
    count(distinct artist_key)                          as artists,
    bool_or(during_run)                                 as had_run,
    mode(artist_name)                                   as top_artist
from {{ ref('silver_play_context') }}
group by session_id
