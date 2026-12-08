-- What each source contributed after cross-source dedupe, next to what it
-- delivered to Bronze, so the dedupe is visible rather than assumed.
with raw as (select source, count(*) as staged from {{ ref('stg_plays') }} group by 1),
kept as (
    select source, count(*) as kept, min(local_date) as first_date, max(local_date) as last_date,
        any_value(played_at_kind) as time_kind, bool_or(ms_estimated) as any_estimated
    from {{ ref('silver_plays') }} group by 1
)
select r.source, r.staged, coalesce(k.kept, 0) as kept, r.staged - coalesce(k.kept, 0) as deduped,
       k.first_date, k.last_date, k.time_kind, k.any_estimated
from raw r left join kept k using (source)
