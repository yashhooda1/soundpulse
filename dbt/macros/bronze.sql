{# Read every parquet batch of a Bronze dataset. build.py guarantees each
   dataset has at least an empty schema-only file, so this never globs nothing. #}
{% macro bronze(dataset) -%}
    read_parquet('{{ var("bronze") }}/{{ dataset }}/**/*.parquet', union_by_name = true, hive_partitioning = false)
{%- endmacro %}

{# Normalise a title for matching across sources: lower-case, drop
   "(Remastered 2011)", "- Radio Edit", "(feat. X)" and stray punctuation. #}
{% macro match_key(col) -%}
    trim(regexp_replace(regexp_replace(regexp_replace(lower(coalesce({{ col }}, '')),
        '\s*[\(\[][^\)\]]*(remaster|feat\.|ft\.|with |version|edit|mono|stereo|live)[^\)\]]*[\)\]]', '', 'g'),
        '\s+-\s+.*(remaster|edit|version|mix|live).*$', '', 'g'),
        '[^a-z0-9 ]', '', 'g'))
{%- endmacro %}
