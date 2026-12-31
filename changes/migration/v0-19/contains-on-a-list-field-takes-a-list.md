---
section: true
order: 240
checklist: migrate-data
---
## `contains` on a list field takes a list

On a list or set field that declares its item type, such as
`tags: list[str]`, `contains` now takes a list. It matches a row whose field
holds every item in the given list. PostgreSQL already gave `contains` this
meaning.

The other adapters used to read `contains` on a list differently. The memory
adapter tested one item, so `tags__contains="a"` matched `["a", "b"]` and
`tags__contains=["a"]` matched nothing. Elasticsearch ran a substring match on
one item. SQLite, MySQL, MariaDB and SQL Server ran a substring match on the
list's JSON text, so `tags__contains="a"` also matched `["cat"]`.

On every adapter, `contains` on a list or set field now raises
`IncorrectUsageError` for these values:

- a value that is not a list, a tuple or an `F` column reference, such as
  `tags__contains="a"`
- an empty list
- a list that holds a list, a tuple, a set or a dict
- a list that holds `None`, which only the memory adapter matched. Filter
  missing values with `isnull`.

SQLite, MySQL, MariaDB and SQL Server store a list or set as JSON text and
cannot compare its items. On these databases, `contains`, `any` and `overlap`
on a list or set field now raise `NotImplementedError`. On SQLite, `any` and
`overlap` raised `AttributeError` before.

`contains` on a string field keeps its substring match on every adapter. A
list, tuple or set value on a string field now raises `IncorrectUsageError`.

On Elasticsearch, a list or set field now maps to `text` with a `wildcard`
sub-field named `keyword` when its items are `str`, `uuid.UUID`, members of an
Enum whose values are all `str`, or `str` choices. Elasticsearch used to choose
the mapping of such a list field from the first item it stored. Protean 0.18
mapped a set field to `keyword`. `contains` reads the sub-field and matches an
item of any length.

### Who is affected

- **A filter that passes one item to `contains` on a list or set field**: The
  filter raises `IncorrectUsageError`.
- **A filter that passes a list to `contains` on a string field**: The filter
  raises `IncorrectUsageError`.
- **A filter with `contains`, `any` or `overlap` on a list or set field on
  SQLite, MySQL, MariaDB or SQL Server**: The filter raises
  `NotImplementedError`.
- **An existing Elasticsearch index with an item longer than 256 characters in
  a list field that now maps to `text`**: The index keeps its dynamic mapping,
  whose `keyword` sub-field holds no item longer than 256 characters. `contains`
  misses such an item until you drop, recreate and reindex the index.
- **An existing Elasticsearch index whose first stored item in such a field was
  date-shaped, such as `"2026-01-01"`**: The field keeps its `date` mapping
  until you drop, recreate and reindex the index. Until then, `contains`
  matches nothing, and a save of an item that is not a date raises
  `DatabaseError`.
- **An existing Elasticsearch index that has no mapping for such a field**: The
  index has stored no item in the field, and Elasticsearch still chooses the
  mapping from the first one. A date-shaped first item gives the field the
  `date` mapping, with the results above. Drop, recreate and reindex the index
  before you save an item.
- **An Elasticsearch index that 0.18 created, with such a set field**: The field
  keeps its `keyword` mapping, which has no sub-field. `contains` matches nothing
  until you drop, recreate and reindex the index.
- **A filter with `any`, `overlap`, `gt`, `gte`, `lt` or `lte` on an
  Elasticsearch field that had the `date` mapping**: On the new index, these
  lookups compare the given value with the single words of an item and raise no
  error. `any=["2026-01-01"]` and `overlap=["2026-01-01"]` match nothing. With
  `["2026-01-01"]` and `["2026-03-03"]` stored, `gt="2026-02-01"` used to match
  the second and now matches neither. `lt="2026-02-01"` used to match the first
  and now matches both.
- **An `order_by` on an Elasticsearch list or set field that now maps to
  `text`**: On the new index, `order_by` raises `DatabaseError`, even when the
  index holds no document. It used to sort a field with the `date` mapping. When
  a list field had no stored item, the filter returned its rows unsorted.

### How to migrate

To match one item, pass a one-item list to `contains`:

```python
# fragment
# Before
repository.query.filter(tags__contains="urgent")

# After
repository.query.filter(tags__contains=["urgent"])
```

To filter a list or set field by item, use the memory, PostgreSQL or
Elasticsearch adapter.

To give an existing Elasticsearch index the new mapping, follow the
[Elasticsearch reindex steps](#reindex-an-elasticsearch-index). In step 3, check
that the field has the type `text` and a `keyword` sub-field of the type
`wildcard`.

To match a date-shaped item on the new index, use
`tags__contains=["2026-01-01"]` in place of `any`. In place of `overlap`, combine
one `contains` filter per item with `Q` and `|`.

To keep `gt`, `gte`, `lt`, `lte` or `order_by` on a field of ISO 8601 dates, map
the field to `Keyword()` in a
[custom model](../../reference/adapters/database/elasticsearch.md#custom-elasticsearch-model)
before you reindex. In step 3, check that the field has the type `keyword`. All
of these lookups, and `any`, `overlap` and `contains`, then compare whole items.
