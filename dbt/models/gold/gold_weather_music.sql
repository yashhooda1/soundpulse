-- Music × weather. For each condition: how much listening happens in it,
-- and which artist is over-represented there relative to overall listening
-- (lift = share of minutes in this condition ÷ share of minutes overall).
with p as (select * from {{ ref('silver_play_context') }} where is_stream and weather_condition is not null and weather_condition <> 'Unknown'),
overall as (
    select artist_key, sum(ms_played) / sum(sum(ms_played)) over () as share
    from p group by artist_key
),
cond as (
    select weather_condition, artist_key, arg_max(artist_name, played_end_utc) as artist_name,
        sum(ms_played) as ms,
        sum(ms_played) / sum(sum(ms_played)) over (partition by weather_condition) as share
    from p group by 1, 2
),
lift as (
    select c.weather_condition, c.artist_name, round(c.share / o.share, 2) as lift, round(c.ms / 60000.0) as minutes,
        row_number() over (partition by c.weather_condition order by c.share / o.share desc) as rn
    from cond c join overall o using (artist_key)
    where c.ms >= 30 * 60000       -- at least 30 min in that condition, so a single play can't win
)
select
    'condition' as dimension,
    p.weather_condition as bucket,
    round(sum(p.ms_played) / 60000.0) as minutes,
    round(100.0 * sum(p.ms_played) / sum(sum(p.ms_played)) over (), 1) as share_pct,
    mode(p.artist_name) as top_artist,
    any_value(l.artist_name) as signature_artist,
    any_value(l.lift) as signature_lift
from p left join lift l on l.weather_condition = p.weather_condition and l.rn = 1
group by p.weather_condition
union all
select 'temperature', temp_band, round(sum(ms_played) / 60000.0),
    round(100.0 * sum(ms_played) / sum(sum(ms_played)) over (), 1), mode(artist_name), null, null
from p where temp_band is not null
group by temp_band
