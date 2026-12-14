-- Top tag per artist = the artist's genre, from Last.fm or MusicBrainz
-- (whichever tagged the artist; each artist is only tagged once). Plus any
-- genres Spotify still returns on top-artist snapshots, used only when
-- neither has one. The source comes from the Bronze folder name.
with lastfm as (
    select distinct on ({{ match_key('artist_name') }})
        {{ match_key('artist_name') }} as artist_key, tag as genre,
        case when filename like '%source=musicbrainz%' then 'musicbrainz' else 'lastfm' end as genre_source
    from read_parquet('{{ var("bronze") }}/artist_tags/**/*.parquet',
                      union_by_name = true, hive_partitioning = false, filename = true)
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
