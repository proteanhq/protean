# Elasticsearch

The Elasticsearch provider uses the [DSL module](https://elasticsearch-py.readthedocs.io/en/stable/dsl.html) that ships with the `elasticsearch` client (`elasticsearch.dsl`) for document store operations, making it suitable for search and analytics workloads.

## Overview

Elasticsearch is a document-oriented provider designed for:

- **Full-text search** across domain data
- **Analytics and aggregation** workloads
- **Read-optimized views** when combined with projections

Unlike relational providers, Elasticsearch does not support real transactions or raw queries. It is best used for read-heavy workloads where eventual consistency is acceptable, or alongside a relational provider for write operations.

## Installation

```
pip install "protean[elasticsearch]"

# Or install the client separately
pip install "elasticsearch>=8.18.0,<9.0.0"
```

## Configuration

```
[databases.default]
provider = "memory"

[databases.search]
provider = "elasticsearch"
database_uri = { hosts = ["${ELASTICSEARCH_HOST|http://localhost:9200}"] }
NAMESPACE_PREFIX = "${PROTEAN_ENV}"
NAMESPACE_SEPARATOR = "-"
SETTINGS = { number_of_shards = 3 }
```

Aggregates declared with `database="search"` are stored in Elasticsearch. `${ELASTICSEARCH_HOST|...}` reads the host from the `ELASTICSEARCH_HOST` environment variable, and uses the value after `|` when it is not set.

The provider reads `NAMESPACE_PREFIX`, `NAMESPACE_SEPARATOR` and `SETTINGS` in upper case only. In lower case they are ignored.

### Configuration Options

| Option                | Default  | Description                                                                                                                                                                                                                                   |
| --------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `provider`            | Required | Must be `"elasticsearch"` for Elasticsearch                                                                                                                                                                                                   |
| `database_uri`        | Required | A table with a `hosts` list. Each host is a `scheme://host:port` URL. A host without a scheme gets `http`, or `https` when `USE_SSL` is true. A host without a port gets port 9200, except an `https://` URL, which the client gives port 443 |
| `NAMESPACE_PREFIX`    | `None`   | Prefix for index names (e.g. `prod` → `prod_person`)                                                                                                                                                                                          |
| `NAMESPACE_SEPARATOR` | `"_"`    | Character joining prefix and index name                                                                                                                                                                                                       |
| `SETTINGS`            | `None`   | Index settings passed as-is to Elasticsearch                                                                                                                                                                                                  |

### Namespace Prefixing

Index names are derived from aggregate class names. When `NAMESPACE_PREFIX` is set, it is prepended to every index name:

| Prefix | Separator     | Aggregate | Index Name    |
| ------ | ------------- | --------- | ------------- |
| `prod` | `_` (default) | `Person`  | `prod_person` |
| `prod` | `-`           | `Person`  | `prod-person` |
| (none) | —             | `Person`  | `person`      |

The prefix also applies to a `schema_name` set on a database model. A model with `schema_name="customer_index"` under the prefix `prod` reads and writes the index `prod_customer_index`. An `ElasticsearchModel` that declares an inner `Index` class with a `name` keeps that name as given, with no prefix. An `ElasticsearchModel` with no inner `Index` takes its index name from its `schema_name`, or from the aggregate's schema name when the model sets none.

Using `NAMESPACE_PREFIX = "${PROTEAN_ENV}"` lets you share a single Elasticsearch cluster across environments by giving each environment a distinct prefix.

## Capabilities

The Elasticsearch provider supports the following capabilities:

- **CRUD**: Create, Read, Update, Delete single records
- **FILTER**: Query/filter records with lookup criteria
- **BULK_OPERATIONS**: `update_all()`, `delete_all()`
- **ORDERING**: Server-side ordering of results
- **SCHEMA_MANAGEMENT**: Create/drop indices
- **OPTIMISTIC_LOCKING**: Version-based concurrency control
- **TRANSACTIONS**: No transaction support (session has no-op commit/rollback)
- **SIMULATED_TRANSACTIONS**: Not applicable
- **RAW_QUERIES**: Not supported
- **CONNECTION_POOLING**: Managed by the `elasticsearch` client internally
- **SCHEMA_MIGRATIONS**: Index changes are not versioned
- **NATIVE_JSON**: Elasticsearch stores JSON natively, but this flag refers to SQL-style JSON columns
- **NATIVE_ARRAY**: No SQL-style array columns
- **BOUNDED_DELETE**: Deletes up to `limit` rows in one operation, without a separate read of their ids
- **NATIVE_CLAIM**: Claims rows in one statement
- **FILTERED_CLAIM_CANDIDATES**: Leaves held rows out of a claim's candidates
- **INSERT_IF_ABSENT**: Writes a row only when no other row holds its unique key, in one atomic step. Without it, `save_if_absent` checks the key and then saves, and Elasticsearch keeps both rows when two writers pass the check together.

## Indexes

Elasticsearch does not use relational indexes, so portable [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) declarations are not translated into DDL here. Configure search behavior through the Elasticsearch field mapping (below) instead. Index declarations on an aggregate remain valid (they are honored by SQL providers); they are not applied by this adapter.

## Field Mapping

Protean auto-generates an explicit Elasticsearch mapping for every aggregate. Each Protean field type is mapped to an appropriate `elasticsearch.dsl` field type:

| Protean Field                                                                           | ES Mapping Type                                    | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| --------------------------------------------------------------------------------------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `str` with `max_length` up to 8191                                                      | `keyword`                                          | Exact match, sortable, aggregatable                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `str` with no `max_length` or one over 8191                                             | `text` with a `wildcard` sub-field named `keyword` | Holds a value of any length. A field with `choices`, or declared with `auto()`, maps to `keyword`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| An identifier annotated `str`, `int` or `uuid.UUID`                                     | `keyword`                                          | Identity fields                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| An Enum whose values are all `str`                                                      | `keyword`                                          | Holds the member's value, with no `max_length`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| An Enum whose values are all `int`                                                      | `integer`                                          | Holds the member's value                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| A field with `choices`                                                                  | The type its values share                          | `int` choices map to `integer`, or to `long` when a choice needs 64 bits and to `keyword` when one needs more. `float` choices map to `float`, or to `double` when a choice has no exact 32-bit form. `bool` choices map to `boolean` and date choices to `date`. Datetime choices map to `date`, or to `keyword` when a choice has a part finer than a millisecond. `timedelta` choices map to `long`, or to `keyword` when a choice holds more microseconds than 64 bits can. Choices of any other type, such as `str`, `time` or `Decimal`, and choices of mixed types map to `keyword` |
| `uuid.UUID`                                                                             | `keyword`                                          | Holds the lowercase hyphenated text                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `int`                                                                                   | `integer`                                          |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `float`                                                                                 | `float`                                            |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `Decimal`                                                                               | `keyword`                                          | Holds the exact value as text, with no trailing zeros after the point and no exponent, such as `1.1` for `1.10` and `0` for `-0`. An `int` or a `float` value becomes the same text. A range filter or a sort raises `IncorrectUsageError` unless a custom model maps the field to a numeric type                                                                                                                                                                                                                                                                                          |
| `bool`                                                                                  | `boolean`                                          |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `datetime.datetime`                                                                     | `date`                                             |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `datetime.date`                                                                         | `date`                                             |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `datetime.time`                                                                         | `keyword`                                          | Holds the ISO 8601 text, such as `09:30:00`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `datetime.timedelta`                                                                    | `long`                                             | Holds the whole number of microseconds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `list[T]` or `set[T]`, with `str`, `uuid.UUID`, `str`-valued Enum or `str` choice items | `text` with a `wildcard` sub-field named `keyword` | `contains` reads the sub-field and matches an item of any length. The document holds a set as a list                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Any other `list[T]` or `set[T]`, such as a list of value objects                        | *(dynamic)*                                        | Uses ES dynamic mapping. The document holds a set as a list                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `dict[str, T]`                                                                          | *(dynamic)*                                        | Uses ES dynamic mapping                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |

A string field with a `max_length` of 8191 or less maps to `keyword`. It supports exact matching, sorting and aggregations. Elasticsearch refuses a `keyword` value over 32766 bytes, and 8191 characters is the longest string that always fits in UTF-8.

A string field with no `max_length`, or a `max_length` over 8191, maps to `text` with a `wildcard` sub-field named `keyword`. The `wildcard` sub-field holds a value of any length. Every lookup on the field reads the sub-field, except `isnull`. An `order_by` on the field sorts by the sub-field, in code point order, as `keyword` does. Identifier fields and `str` fields declared with `auto()` always map to `keyword`. A string field with `choices` and an Enum field with `str` values also map to `keyword`.

On a list or set field that maps to `text`, `contains` reads the `wildcard` sub-field and compares whole items. `exact` and `in` [raise an error](#limitations). Every other lookup, and `order_by`, reads the `text` field. Elasticsearch splits each item of a `text` field into lowercase words:

- `any` and `overlap` compare each given value with single words. They miss an item such as `"Urgent"`, `"in-progress"` or `"2026-01-01"`, and every `uuid.UUID` item. Use `contains` to match these items.
- `gt`, `gte`, `lt` and `lte` compare the given value with single words. On the item `"2026-03-03"`, `gt="2026-02-01"` does not match and `lt="2026-02-01"` does.
- `order_by` raises `DatabaseError`, also on an index that holds no document.

To compare whole items in these lookups and in `order_by`, map the field to `Keyword()` in a [custom model](#custom-elasticsearch-model). A save then raises `DatabaseError` for an item over 32766 bytes.

A `list`, `set` or `dict` of `Decimal` holds the same text for each value. A saved `Decimal("1.10")` loads as `Decimal("1.1")`. The two are equal. When you load an aggregate, a field with `choices` holds the choice as you declared it, such as `Decimal("1.50")`. `only()` returns `Decimal("1.5")` for the same choice.

A value object inside a list, a set, a dict or another value object is stored as a JSON object. A `Decimal` in that object keeps the text of `str()`, such as `1.10` or `1E+25`, and loads as you saved it.

`exact` and `in` on a field match equal `Decimal` values, so `amount=Decimal("1.1")` finds a document saved with `Decimal("1.10")`. `any`, `overlap` and `contains` on a list or set do the same. These limits apply:

- Filters and `update_all()` use a `str` as you wrote it, so `filter(amount="1.50")` misses the stored `1.5`. Pass a `Decimal`.

- `gt`, `gte`, `lt`, `lte` and a sort raise `IncorrectUsageError` on a `Decimal` field, because Elasticsearch compares the stored text and puts `10` before `9`. The sort can come from `order_by()` or `delete_top()`. To compare numbers:

  1. Map the field to a numeric type, such as `Double()`, in a [custom model](#custom-elasticsearch-model). A `Double()` field stores, loads and compares about 16 significant digits.
  1. [Recreate the index and reindex](https://docs.proteanhq.com/dev/guides/migration/v0-19/#reindex-an-elasticsearch-index). Protean checks the model and never reads the mapping of the index. On an index that still maps the field to `keyword`, these queries raise no error and compare text.

- A projection can name a `Decimal` field in its `order_by` option. Without the numeric mapping, `get()`, `find_by()` and the save of a new record then raise `IncorrectUsageError`. So does a query that loads records with no `order_by()` of its own. `count()` raises no error. A projector that saves a new record raises the error too. A rebuild of the projection deletes its records and skips each event whose projector raises. Before a rebuild, map the field to a numeric type or remove it from the option.

- On a list or set of `Decimal`, `gt`, `gte`, `lt` and `lte` raise no error. With the default mapping, they compare text without its minus sign, so `gt=Decimal("0.5")` finds a stored `-3`. A sort raises `DatabaseError`. An index that maps the items to a numeric type compares numbers.

- `startswith` and the other text lookups read the stored text, so `startswith=Decimal("1.0")` finds every text that starts with `1`.

- By default, Elasticsearch gives the items of a list or set of `Decimal` a `.keyword` sub-field that leaves out a text longer than 256 characters. `any`, `overlap` and `contains` do not find such an item. To find it, map the field to `Keyword()` in a [custom model](#custom-elasticsearch-model).

- An index that first stored the list or set as JSON numbers maps its items to `float`. `any`, `overlap` and `contains` compare about 7 significant digits there, until you recreate the index.

- `update_all()` raises `DatabaseError` for a `Decimal` that is `NaN` or infinite.

- In a `Decimal` field, or a list, set or dict of `Decimal`, a save and `update_all()` raise `DatabaseError` for a value whose text is longer than 32766 characters, such as `1E+40000`. A filter raises it for the same value. A value object stored as a JSON object accepts the value and holds the text `1E+40000`.

Documents saved before 0.19 hold JSON numbers. [Save them again](https://docs.proteanhq.com/dev/guides/migration/v0-19/#elasticsearch-stores-a-decimal-as-exact-text) so that filters find them.

Existing indexes

An index that already maps a string field as `keyword` keeps that mapping. Elasticsearch cannot change a field's type in place. Drop and recreate the index, then reindex the data, to get the `text` mapping.

Until then, every lookup on such a field except `isnull` reads `<field>.keyword`, which the old index lacks. These lookups return no rows and raise no error. A `filter` that sorts on the field drops the sort. `delete_top` with the field as its sort key raises `DatabaseError`.

An existing index does not get the `wildcard` sub-field of a list or set field either. Until you recreate the index and reindex the data, `contains` can miss an item, and a save can fail. See [the 0.19 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-19/#contains-on-a-list-field-takes-a-list).

For an index with a `timedelta` or set field that Protean 0.18 created, see the [0.19 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-19/#time-timedelta-and-set-fields-get-columns-of-their-own-type).

If you need full-text search with analyzers, define a custom Elasticsearch Model (see below).

## Custom Elasticsearch Model

Declare a custom model as a subclass of `DatabaseModel` when you need ES-specific field tuning (analyzers, multi-fields, normalizers, etc.). User-defined fields take precedence; unmapped attributes are filled in automatically from the aggregate. This example needs a running Elasticsearch server:

```
# fragment
import os

from elasticsearch import dsl

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Articles")
domain.config["databases"]["default"] = {
    "provider": "elasticsearch",
    "database_uri": {
        "hosts": [os.environ.get("ELASTICSEARCH_HOST", "http://localhost:9200")]
    },
}


class Article(Aggregate):
    title: str | None = None
    body: str | None = None
    category: str | None = field(max_length=255, default=None)


class ArticleModel(DatabaseModel, part_of=Article, schema_name="articles"):
    # Full-text search with .keyword subfield for exact match
    title = dsl.Text(analyzer="standard", fields={"keyword": dsl.Keyword()})
    # Full-text search only
    body = dsl.Text(analyzer="english")
    # category is not listed: auto-mapped as Keyword from the aggregate


domain.init()
```

The index is named `articles`, from the database model's `schema_name` option. `title` and `body` are mapped as `text`, and `category` as `keyword`.

Note

Index settings come from the `SETTINGS` configuration option. For a custom model written as a plain class, as above, Protean builds the model's `Index` inner class itself, so `settings` declared on that class are not used. A custom model that already subclasses Protean's `ElasticsearchModel` keeps its own `Index` class.

Note

When a custom model written as a plain class defines a `Text` field, every lookup on it reads its `.keyword` sub-field, and so does an `order_by` on it. Three exceptions apply:

- `isnull` reads the field itself.
- `any`, `overlap` and `contains` on a list or set of `Decimal` follow the rule at the end of this note.
- `gt`, `gte`, `lt`, `lte` and a sort on a `Decimal` field raise `IncorrectUsageError`, with or without the sub-field. Map the field to a numeric type instead of `Text`.

Give each `Text` field a `keyword` sub-field, as `fields={"keyword": Keyword()}` does. On a `Text` field without one, the lookups that need the sub-field match nothing. A `filter` drops the sort, and `delete_top` raises `DatabaseError`. A custom model that subclasses `ElasticsearchModel` reads each field itself, with the same two `Decimal` exceptions.

On a list or set of `Decimal`, `any`, `overlap` and `contains` read the `.keyword` sub-field in both kinds of model. On a `Text`, `MatchOnlyText` or `SearchAsYouType` field without one they match nothing. On a field of another type, such as `Keyword` or `Double`, they read the field itself when it has no such sub-field.

## Limitations

- **No Real Transactions**: Elasticsearch does not support ACID transactions. The session object provides no-op `commit()` and `rollback()` methods. Data is indexed immediately on write. Use it for projections, and keep an aggregate whose changes must commit together on a provider with transactions.
- **Eventual Consistency**: Newly indexed documents may not be immediately searchable. Elasticsearch refreshes indices periodically (default: 1 second).
- **No Whole-Collection Filters**: On a list or set field, `exact` and `in` raise `IncorrectUsageError` for a single item and `NotImplementedError` for any other value, `None` included. Elasticsearch indexes the items of an array and keeps neither their order nor their duplicates. On a field that holds single values of a declared type, such as `list[str]`, use `contains` to match items.
- **No Raw Queries**: The `raw()` method is not supported. Use the Elasticsearch DSL directly if you need advanced query features.
- **Requires Running Service**: Elasticsearch must be installed and running. Use `make up` to start Protean's Docker-based development services.

## Related pages

- Learn about [database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities) in detail
- Explore [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md) for transactional workloads
- Understand the [ports and adapters architecture](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md)
