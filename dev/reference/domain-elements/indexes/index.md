# Indexes

Applies to: DDD · CQRS · Event Sourcing

`Index` declarations tell the persistence layer which indexes to create for an aggregate, entity, or projection. They are passed as the `indexes=` class keyword on an `Aggregate`, `Entity`, or `Projection` subclass and are honored by every database adapter that can support them. (Projections, as read-optimized query models, are an especially natural place to declare indexes.)

```
from protean import Aggregate, Domain, Index, Q
from protean.fields import field

domain = Domain(name="Ordering")


class Order(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
        Index("email", unique=True),
        Index("status", where=Q(status__in=["pending", "failed"]), name="ix_active"),
    ],
):
    email: str | None = field(max_length=254, default=None)
    status: str | None = field(max_length=20, default=None)
    priority: int | None = None
```

[ADR-0014](https://docs.proteanhq.com/dev/adr/0014-aggregate-metadata-decorator-params-over-meta-class/index.md) records why indexes are element options instead of a `class Meta:` block, and why portable indexes go on the aggregate while storage-specific tuning goes on the model. [ADR-0051](https://docs.proteanhq.com/dev/adr/0051-declare-an-element-with-a-class-statement/index.md) records why element options are class keywords.

______________________________________________________________________

## `Index`

```
# fragment
Index(*fields, name=None, unique=False, desc=(), where=None, include=())
```

| Parameter | Type                                                                              | Default | Description                                                                                                                                                                                                                                  |
| --------- | --------------------------------------------------------------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `*fields` | `str`                                                                             | —       | **Required.** One or more domain names, in index order. At least one.                                                                                                                                                                        |
| `name`    | \`str                                                                             | None\`  | `None`                                                                                                                                                                                                                                       |
| `unique`  | `bool`                                                                            | `False` | Enforce uniqueness across the indexed fields. Protean raises `IncorrectUsageError` for `unique=True` on an event-sourced aggregate or its entities, and for a dict, list or set field, or a nested value object that holds one, in `fields`. |
| `desc`    | `tuple[str, ...]`                                                                 | `()`    | Subset of `fields` to index in descending order. Every entry must also appear in `fields`.                                                                                                                                                   |
| `where`   | [`Q`](https://docs.proteanhq.com/dev/concepts/internals/query-system/index.md) \` | None\`  | `None`                                                                                                                                                                                                                                       |
| `include` | `tuple[str, ...]`                                                                 | `()`    | Domain names of the covering (non-key) columns. Honored on PostgreSQL and SQL Server; ignored with a warning elsewhere.                                                                                                                      |

`Index` is a frozen value object. An index takes the names a query takes:

| Attribute                            | Name in an index                  |
| ------------------------------------ | --------------------------------- |
| A field                              | The field name, such as `status`  |
| The link to a parent                 | The link, such as `order_id`      |
| An attribute of a value object field | The path, such as `address__city` |

The adapter translates each name to the column it stores, so an index on a field that a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) renames still names the field.

### Naming

When `name` is omitted, the index name is derived as `<prefix>_<table>_<fields>`, where the prefix is `uq` for unique indexes and `ix` otherwise:

| Declaration                   | Derived name (table `order`) |
| ----------------------------- | ---------------------------- |
| `Index("status", "priority")` | `ix_order_status_priority`   |
| `Index("email", unique=True)` | `uq_order_email`             |

A path keeps one underscore in the derived name: `Index("address__city")` gives `ix_order_address_city`. A field named `level__in` keeps both underscores, as does a path when another attribute already takes the name with one.

When you need a stable, well-known identifier (for example to reference it from a migration or a monitoring query), provide an explicit `name=`.

______________________________________________________________________

## `Index.from_sql`

```
# fragment
Index.from_sql(dialect, ddl, name=None) -> RawIndex
```

`Index.from_sql` declares dialect-specific DDL that the portable `Index` API cannot model (GIN/GiST/BRIN, expression indexes, dialect-only options). The schema generator and the SQLAlchemy adapter emit the verbatim `ddl` **only** when the configured dialect matches `dialect`. For a table in another schema, the `ddl` names that schema.

A raw index belongs to the storage, so you declare it in the `indexes=` option of a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md). An aggregate, entity or projection takes only portable `Index` entries. An `Index.from_sql` entry there raises `IncorrectUsageError` when you register the element. A database model takes only `Index.from_sql` entries, and a portable `Index` there raises `IncorrectUsageError`.

```
class Order(Aggregate):
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


class OrderModel(
    DatabaseModel,
    part_of=Order,
    indexes=[
        Index.from_sql(
            "postgresql",
            'CREATE INDEX ix_order_data_gin ON "order" USING gin (data jsonb_path_ops)',
        ),
    ],
):
    pass
```

| Parameter | Type  | Description                                                                              |
| --------- | ----- | ---------------------------------------------------------------------------------------- |
| `dialect` | `str` | Dialect the DDL targets (`"postgresql"`, `"sqlite"`, `"mssql"`, `"mysql"`, `"mariadb"`). |
| `ddl`     | `str` | Verbatim `CREATE INDEX …` statement.                                                     |
| `name`    | \`str | None\`                                                                                   |

`dialect` must be one the framework renders index DDL for: `"postgresql"`, `"sqlite"`, `"mssql"`, `"mysql"`, or `"mariadb"`. The name is matched by exact string, so a typo (`"postgres"`) or an unsupported dialect (`"oracle"`) raises `IncorrectUsageError` when you register the database model. Such a declaration would otherwise render no index on any dialect, so the error names it at the point you declare it rather than dropping it silently.

`RawIndex` is the return type of `from_sql`. You never construct it directly, always go through `Index.from_sql`.

______________________________________________________________________

## Dialect support

The portable subset (composite, descending, unique, naming) is honored everywhere indexes apply. Protean honors the opt-in features (`where`, `include`) only where the dialect supports them, and elsewhere builds a full index with a logged warning. A declaration never fails because of an unsupported opt-in.

| Feature                             | PostgreSQL           | SQLite               | SQL Server           | MySQL                | Memory                           | Elasticsearch |
| ----------------------------------- | -------------------- | -------------------- | -------------------- | -------------------- | -------------------------------- | ------------- |
| Composite, `unique`, `desc`, naming | ✅                   | ✅                   | ✅                   | ✅                   | `unique` enforced; rest advisory | —             |
| `where` (partial index)             | ✅                   | ✅                   | ⚠️ falls back        | ⚠️ falls back        | advisory                         | —             |
| `include` (covering columns)        | ✅                   | ⚠️ falls back        | ✅                   | ⚠️ falls back        | advisory                         | —             |
| `Index.from_sql`                    | matched dialect only | matched dialect only | matched dialect only | matched dialect only | —                                | —             |

The MySQL column above covers MariaDB too, because one provider serves both. `Index.from_sql` matches the connection URI's dialect, which SQLAlchemy names `mysql` or `mariadb`.

- **SQLAlchemy providers (PostgreSQL, SQLite, SQL Server, MySQL)** translate declarations into SQLAlchemy `Index` constructs at table-build time, emitted by `create_all()` / `protean db setup`. Unsupported `where`/`include` log a warning and fall back to a full index.
- **MySQL** additionally caps an indexed string: InnoDB allows 3072 bytes per index key, or 768 `utf8mb4` characters across the **whole** index. A declaration with string columns over that limit raises `IncorrectUsageError` naming the index and its fields. A composite index is the sum of its columns. See the [MySQL provider page](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#string-columns-used-as-keys).
- **SQL Server** refuses a `max` type, such as `VARCHAR(max)`, as an index key column. A declaration with such a key column raises `IncorrectUsageError` naming the index and its fields. The same column is accepted in `include=`. See the [SQL Server provider page](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#string-columns-used-as-keys).
- **Memory** validates declarations for shape and enforces **unique** indexes: a duplicate insert or update that violates a single-column or composite `Index(..., unique=True)` raises `ValidationError` (NULLs treated as distinct, matching PostgreSQL/SQLite). Non-unique indexes are advisory, so you can develop against the memory provider and switch to a SQL backend without code changes.
- **Elasticsearch** does not map relational indexes. Use Elasticsearch field mappings.
- **Non-SQL backends** (memory, Elasticsearch, and cache stores such as Redis for cache-backed projections) **silently ignore** non-unique index declarations. No warning is emitted (memory being the exception that enforces `unique`). Declarations stay valid (field references are still checked at `Domain.init()`) and take effect if the element is later persisted to a SQL backend. Warnings are emitted **only** by SQL providers, and only for an opt-in (`where=`/`include=`) a specific dialect cannot honor.

See the per-adapter pages under [Databases](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) for specifics.

______________________________________________________________________

## Sort indexes

SQLite, MySQL, MariaDB and SQL Server sort NULL before other values, and Protean [places empty fields last](https://docs.proteanhq.com/dev/reference/adapters/database/#sort-order-of-empty-fields) in ascending order. To do so, it sorts an optional column by an extra key first. A declared index does not hold that key, so the database cannot serve the sort from it.

For each declared `Index` that covers an optional field, Protean builds a second index that does hold the key. The declared index stays, and filters read it. A field with a default counts as optional here, because its column accepts an empty value.

| Database                        | Sort index | Where the key is stored                    |
| ------------------------------- | ---------- | ------------------------------------------ |
| SQLite, MySQL 8.0.13 and later  | Yes        | In the index                               |
| MariaDB, SQL Server             | Yes        | In a generated column named `_nl_<column>` |
| MySQL before 8.0.13, PostgreSQL | No         |                                            |

- **Name**: The sort index takes the declared index's name with an `_nl` suffix, such as `ix_order_placed_at_nl`. Protean shortens a name that is longer than the database allows and ends it with a hash of the full name. MySQL and MariaDB allow 64 characters.
- **Columns**: The key of each optional column comes before the column, so an optional column takes two key parts.
- **Uniqueness**: The sort index is not unique. The declared index enforces `unique=True`.
- **Generated columns**: Protean maps no field to them, so entities and `to_dict()` leave them out. A raw `SELECT *` returns them.
- **Key limits**: Protean builds no sort index that would pass 16 key parts or 3072 bytes on MySQL and MariaDB, or 32 key columns or 1700 bytes on SQL Server.
- **Outbox**: The outbox table follows the same rule for its `ix_outbox_active`, `correlation_id` and `ix_outbox_hold_back` indexes.

With no sort index, a sort returns the same order, and the database sorts the matching rows itself.

Set `null_sort_indexes = false` in the [database's configuration](https://docs.proteanhq.com/dev/reference/configuration/#databases) to build the declared indexes only, with no generated columns. On a database that already has sort indexes, the next generated migration drops them and their generated columns. A table that declares an `Index.from_sql` without a `name` keeps its sort indexes, and you drop them by hand.

______________________________________________________________________

## Validation

Registering an aggregate, entity or projection raises `IncorrectUsageError` on a `RawIndex` in its `indexes`. `Domain.init()` checks the portable declarations after reference resolution, and raises `IncorrectUsageError` on:

- a name in `fields`, `include` or `where` that no query on the element can use. A stored name such as `address_city`, a whole value object field and the parent object, such as `order`, are such names, and the message gives the name to use. For a column name that only a database model sets, the message lists the names a query can use;
- on a concrete element, a key field in `fields` annotated `str` with no `max_length`, including an attribute that a path names. An `auto()` identifier on the `uuid` strategy is exempt, because its column is `VARCHAR(36)`;
- a `desc` entry not present in `fields`;
- a list entry that is not an `Index`;
- an `Index` with `unique=True` on an event-sourced aggregate or on an entity in its cluster;
- on a concrete element, an `Index` with `unique=True` that names a dict, list or set field in `fields`, including one inside a value object that a path names. A nested value object counts too when one of its fields, or a field of a value object nested in it, can hold a dict, a list or a set. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) for the replacements.

Registering a database model raises `IncorrectUsageError` on:

- an `indexes` value that is not a list or tuple;
- an entry that is not a `RawIndex`;
- a `RawIndex` whose `dialect` is not one the framework renders DDL for (`mariadb`, `mssql`, `mysql`, `postgresql`, `sqlite`);
- a `RawIndex` whose `dialect` the model's `database_type` never applies. A `mysql` model takes `mysql` and `mariadb`. A `memory` or `elasticsearch` model takes none. A model with no `database_type`, or with a database type from a plugin adapter, takes any rendered dialect.

A `RawIndex`'s DDL string stays opaque: only its `dialect` is checked. Validation rejects a name outside the rendered set (a typo like `postgres`, or a dialect with no renderer) at registration, because every call site would otherwise drop it silently.

______________________________________________________________________

## Generating DDL artifacts

`protean schema render --indexes` renders declared indexes to per-dialect `.sql` files without touching a database. It leaves out the sort indexes and generated columns that `null_sort_indexes` adds. See [`protean schema render`](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-render).

______________________________________________________________________

## Related

- [Element Bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md): The `indexes=` class keyword in context.
- [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md): The how-to guide.
- [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md): When and what to index.
- [ADR-0014](https://docs.proteanhq.com/dev/adr/0014-aggregate-metadata-decorator-params-over-meta-class/index.md): Design rationale.
