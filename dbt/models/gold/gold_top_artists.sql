{% set windows = [('4w', 28), ('6m', 182), ('1y', 365), ('all', none)] %}
with p as (select * from {{ ref('silver_play_context') }} where is_stream),
anchor as (select max(local_date) as d from p),
{% for w, days in windows %}
w_{{ w }} as (
    select '{{ w }}' as time_window,
        arg_max(artist_name, played_end_utc) as artist_name,
        round(sum(ms_played) / 60000.0) as minutes, count(*) as plays,
        count(distinct track_key) as tracks, any_value(genre) as genre
    from p
    {% if days %}where local_date > (select d from anchor) - {{ days }}{% endif %}
    group by artist_key
){{ "," if not loop.last }}
{% endfor %}
select * from (
    select *, row_number() over (partition by time_window order by minutes desc, plays desc) as rank
    from ({% for w, _ in windows %}select * from w_{{ w }}{{ " union all " if not loop.last }}{% endfor %})
) where rank <= 15
