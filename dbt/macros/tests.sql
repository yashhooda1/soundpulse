{# Small generic tests, so the project needs no packages (CI stays offline-friendly). #}
{% test in_range(model, column_name, min_value, max_value) %}
select * from {{ model }} where {{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }}
{% endtest %}

{% test row_count_equals(model, expected) %}
select n from (select count(*) as n from {{ model }}) where n <> {{ expected }}
{% endtest %}
