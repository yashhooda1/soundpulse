-- Hourly METARs, deduped (the latest day is re-fetched every run), with a
-- single condition per observation. Precipitation/obscuration codes win over
-- sky cover, and thunder wins over rain.
with obs as (
    select distinct on (icao, obs_utc) *
    from {{ bronze('weather_hourly') }}
    where obs_utc is not null
    order by icao, obs_utc, ingested_at desc
)
select
    icao,
    obs_utc,
    temp_f,
    dewpoint_f,
    wind_kt,
    precip_in,
    sky,
    wxcodes,
    case
        when wxcodes similar to '.*TS.*'                          then 'Thunderstorm'
        when wxcodes similar to '.*(SN|PL|GS|GR|FZ).*'            then 'Snow / ice'
        when wxcodes similar to '.*(RA|DZ|SH|UP).*'               then 'Rain'
        when wxcodes similar to '.*(FG|BR|HZ).*'                  then 'Fog / haze'
        when sky in ('OVC', 'VV')                                 then 'Overcast'
        when sky in ('BKN', 'SCT')                                then 'Partly cloudy'
        when sky in ('CLR', 'SKC', 'FEW', 'NSC', 'CAVOK')         then 'Clear'
        else 'Unknown'
    end as condition,
    case
        when temp_f is null then null
        when temp_f < 45 then 'Cold (<45°F)'
        when temp_f < 65 then 'Cool (45–64°F)'
        when temp_f < 80 then 'Mild (65–79°F)'
        when temp_f < 90 then 'Warm (80–89°F)'
        else 'Hot (90°F+)'
    end as temp_band
from obs
