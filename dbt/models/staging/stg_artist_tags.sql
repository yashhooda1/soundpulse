-- Top Last.fm tag per artist = the artist's genre. Plus any genres Spotify
-- still returns on top-artist snapshots, used only when Last.fm has none.
with lastfm as (
    select distinct on ({{ match_key('artist_name') }})
        {{ match_key('artist_name') }} as artist_key, tag as genre, 'lastfm' as genre_source
    from {{ bronze('artist_tags') }}
    where tag is not null and tag_rank = 1
    order by {{ match_key('artist_name') }}, ingested_at desc
),
spotify as (
    select distinct on ({{ match_key('name') }})
        {{ match_key('name') }} as artist_key,
        lower(json_extract_string(genres, '$[0]')) as genre,
        'spotify' as genre_source
    from {{ bronze('spotify_top') }}
    where item_type = 'artists' and json_array_length(genres) > 0
    order by {{ match_key('name') }}, snapshot_date desc
)
select * from lastfm
union all
select s.* from spotify s anti join lastfm l using (artist_key)
