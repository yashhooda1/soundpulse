-- Row counts per layer for the medallion panel on the site.
select 'bronze' as layer, 'plays (all sources, raw)' as dataset, count(*) as row_count from {{ bronze('plays') }}
union all select 'bronze', 'strava_runs', count(*) from {{ bronze('strava_runs') }}
union all select 'bronze', 'weather_hourly (METAR)', count(*) from {{ bronze('weather_hourly') }}
union all select 'bronze', 'artist_tags', count(*) from {{ bronze('artist_tags') }}
union all select 'bronze', 'spotify_top', count(*) from {{ bronze('spotify_top') }}
union all select 'silver', 'silver_plays (deduped)', count(*) from {{ ref('silver_plays') }}
union all select 'silver', 'silver_play_context', count(*) from {{ ref('silver_play_context') }}
union all select 'silver', 'silver_sessions', count(*) from {{ ref('silver_sessions') }}
union all select 'gold', 'gold_daily', count(*) from {{ ref('gold_daily') }}
union all select 'gold', 'gold_run_music', count(*) from {{ ref('gold_run_music') }}
union all select 'gold', 'gold_weather_music', count(*) from {{ ref('gold_weather_music') }}
