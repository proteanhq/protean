---
section: true
order: 100
checklist: migrate-data
---
## Elasticsearch maps a field with `choices` by its values' type

The Elasticsearch adapter used to map every field with `choices` to `keyword`.
It now maps the field by the type its values share:

| Choices | Mapping |
| --- | --- |
| `int` values, or an Enum whose values are all `int` | `integer`, or `long` when a value needs 64 bits |
| `int` values, one of which needs more than 64 bits | `keyword` |
| `float` values | `float`, or `double` when a value has no exact 32-bit form |
| `bool` values | `boolean` |
| `date` values | `date` |
| `datetime` values | `date`, or `keyword` when a value has a part finer than a millisecond |
| `timedelta` values | `long`, or `keyword` when a value holds more microseconds than 64 bits can |
| `str` values, `time` values, `Decimal` values, values of any other type, or values of mixed types | `keyword` |

This covers `level: int = field(choices=[1, 2])` and a field annotated with an
`int`-valued Enum. A `str` field with
`choices` keeps `keyword`, whatever its `max_length`.

### Who is affected

New indexes need nothing.

- **An Elasticsearch index with an `int`, `float`, `bool`, `date`,
  `datetime` or `timedelta` field that has `choices`**: The index keeps the `keyword`
  mapping it was created with. Elasticsearch cannot change a field's type in
  place. Drop and recreate the index, then reindex the data, to get the new
  mapping.

See [Field Mapping](../../reference/adapters/database/elasticsearch.md#field-mapping).
