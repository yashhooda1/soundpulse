select distinct on (activity_id)
    activity_id,
    name,
    sport_type,
    start_utc,
    start_utc + to_seconds(elapsed_s)                    as end_utc,
    elapsed_s,
    moving_s,
    distance_m,
    distance_m / 1609.344                                as distance_mi,
    case when avg_speed_mps > 0 then 1609.344 / avg_speed_mps end as pace_s_per_mi,
    avg_hr
from {{ bronze('strava_runs') }}
where activity_id is not null
order by activity_id, ingested_at desc
