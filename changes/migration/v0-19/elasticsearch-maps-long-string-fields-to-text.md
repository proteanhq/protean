---
section: true
order: 90
checklist: migrate-data
---
## Elasticsearch maps long string fields to `text`

Elasticsearch refuses a `keyword` value over 32766 bytes. Protean used to map
every string field to `keyword`, so a save of a long `str` value failed.

Protean now maps a `str` field with no `max_length`, or a `max_length` over
8191, to `text` with a `wildcard` sub-field named `keyword`. A field with
`choices`, an identifier field and a field declared with `auto()` keep `keyword`. Every lookup except `isnull`,
and every `order_by`, reads the `keyword` sub-field.

### Who is affected

- **Elasticsearch deployments with existing indexes**: An index keeps the
  `keyword` mapping it was created with. Elasticsearch cannot change a
  field's type in place. Drop and recreate the index, then reindex the data,
  to get the `text` mapping. Until then, lookups other than `isnull` on such
  a field read `<field>.keyword`, which the old index lacks. They return no
  rows and raise no error. `delete_top` with the field as its sort key
  raises `DatabaseError`.
- **Custom Elasticsearch models written as plain classes, with a `Text`
  field and no `keyword` sub-field**: Lookups other than `isnull`, and sorts, read `<field>.keyword`,
  which such a field lacks. Add a `keyword` sub-field to the field.
- **Custom Elasticsearch models written as plain classes, with a `Text`
  field and a `keyword` sub-field**: `iexact`, `icontains`, `gt`, `gte`, `lt`, `lte` and sorts
  move from the analyzed field to the sub-field. A `keyword` sub-field with
  `ignore_above` holds no value longer than that limit, so these lookups
  never match such a value. Elasticsearch's dynamic mapping sets
  `ignore_above` to 256. Remove `ignore_above`, or use a `wildcard`
  sub-field.

A custom model that subclasses `ElasticsearchModel` reads each field itself,
as before.

On a `Decimal` field that a custom model maps to `Text`, `gt`, `gte`, `lt`, `lte`
and sorts
[raise `IncorrectUsageError`](#a-range-filter-or-a-sort-on-a-decimal-field-raises-on-elasticsearch),
with or without a `keyword` sub-field.

See [Field Mapping](../../reference/adapters/database/elasticsearch.md#field-mapping).
