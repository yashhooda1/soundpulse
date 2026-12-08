-- Minutes listened by weekday × hour (local time), last 365 days of data.
with p as (select * from {{ ref('silver_play_context') }} where is_stream),
anchor as (select max(local_date) as d from p)
select local_dow as dow, local_hour as hour, round(sum(ms_played) / 60000.0) as minutes, count(*) as plays
from p
where local_date > (select d from anchor) - 365
group by 1, 2
