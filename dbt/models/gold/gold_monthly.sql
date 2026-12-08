select date_trunc('month', local_date)::date as month,
    round(sum(ms_played) / 60000.0) as minutes,
    count(*) as streams,
    count(distinct artist_key) as artists,
    mode(artist_name) as top_artist,
    mode(genre) as top_genre
from {{ ref('silver_play_context') }}
where is_stream
group by 1
