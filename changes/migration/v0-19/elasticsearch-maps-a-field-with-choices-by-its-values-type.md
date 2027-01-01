---
section: true
order: 100
checklist: migrate-data
---
## Elasticsearch maps a field with `choices` by its values' type

The Elasticsearch adapter used to map every field with `choices` to `keyword`.
It now maps the field by
[the type its values share](../../reference/adapters/database/elasticsearch.md#field-mapping), such as
`integer` for `level: int = field(choices=[1, 2])`. A field with `str` choices keeps
`keyword`.

### Who is affected

New indexes need nothing.

- **An Elasticsearch index with an `int`, `float`, `bool`, `date`,
  `datetime` or `timedelta` field that has `choices`**: The index keeps the `keyword`
  mapping it was created with. Elasticsearch cannot change a field's type in
  place. Drop and recreate the index, then reindex the data, to get the new
  mapping.
