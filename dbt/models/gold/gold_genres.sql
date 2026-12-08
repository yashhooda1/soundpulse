-- Genre mix by minutes, all-time and the last 6 months, so the shift shows.
with p as (select * from {{ ref('silver_play_context') }} where is_stream),
anchor as (select max(local_date) as d from p),
tagged as (select *, coalesce(genre, 'untagged') as g from p)
select time_window, genre, minutes, round(100.0 * minutes / sum(minutes) over (partition by time_window), 1) as share_pct,
       row_number() over (partition by time_window order by minutes desc) as rank
from (
    select 'all' as time_window, g as genre, round(sum(ms_played) / 60000.0) as minutes from tagged group by g
    union all
    select '6m', g, round(sum(ms_played) / 60000.0) from tagged
    where local_date > (select d from anchor) - 182 group by g
)
qualify rank <= 12
