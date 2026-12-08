-- config/home_stations.json → one row per date range. Trip overrides get
-- priority 0 so they beat the home station for the same dates.
with cfg as (
    select content::json as j from read_text('{{ var("stations_config") }}')
),
ranges as (
    select 1 as priority, unnest(json_extract(j, '$.home[*]')) as r from cfg
    union all
    select 0 as priority, unnest(json_extract(j, '$.trips[*]')) as r from cfg
)
select
    priority,
    json_extract_string(r, '$.icao')            as icao,
    json_extract_string(r, '$.label')           as label,
    json_extract_string(r, '$.from')::date      as date_from,
    json_extract_string(r, '$.to')::date        as date_to
from ranges
where coalesce(json_extract(r, '$._example')::boolean, false) = false
