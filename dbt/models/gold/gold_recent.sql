select played_end_utc, played_end_local, track_name, artist_name, album_name, source,
       during_run, weather_condition, temp_f, spotify_track_uri
from {{ ref('silver_play_context') }}
order by played_end_utc desc
limit 30
