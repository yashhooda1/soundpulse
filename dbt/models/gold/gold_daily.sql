select local_date as date,
    round(sum(ms_played) filter (where is_stream) / 60000.0, 1) as minutes,
    count(*) filter (where is_stream) as streams,
    count(*) as plays,
    mode(artist_name) filter (where is_stream) as top_artist
from {{ ref('silver_play_context') }}
group by 1
