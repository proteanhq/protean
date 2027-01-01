---
section: true
order: 340
checklist: migrate-data
---
## Identifier columns are NOT NULL, and indexes on optional fields gain a sort index

A plain index cannot serve an ascending sort on an optional field on SQLite, MySQL,
MariaDB and SQL Server, because Protean
[places empty fields last](../../reference/adapters/database/index.md#sort-order-of-empty-fields). Two schema
changes let an index serve these sorts.

The SQL adapter now declares each
[identifier column NOT NULL](../../reference/fields/arguments.md#identifier). PostgreSQL, MySQL, MariaDB and
SQL Server already stored a primary key as NOT NULL, so only SQLite tables change.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, each declared `Index` that
covers an optional field gains a second index, such as `ix_order_placed_at_nl`. On MariaDB
and SQL Server, the table also gains a generated column for each such field.
[Sort indexes](../../reference/domain-elements/indexes.md#sort-indexes) states the names, the columns and the key limits.

The outbox table gains three sort indexes by the same rule. Each outbox insert and status
update writes them.

```toml
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///app.db"
null_sort_indexes = false
```

To build only the declared indexes, set `null_sort_indexes = false` on the database.
Sorts return the same order either way. On a database that already has sort indexes, the
next generated migration [drops them](../../reference/domain-elements/indexes.md#sort-indexes). A table
that declares an `Index.from_sql` without a `name` keeps its sort indexes, and you drop
them by hand.

### Who is affected

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get the
  NOT NULL identifier and the sort indexes.
- **Existing deployments**: Protean does not change an existing table. Generate
  a migration, review it, and apply it:

```shell
protean db migrate -m "add sort indexes"
protean db upgrade
```

Schema autogenerate adds each sort index in the model, and the generated
column on MariaDB and SQL Server. The model has no sort index on a MySQL server
before 8.0.13. On SQLite, schema autogenerate leaves the nullable identifier
column of an existing table as it is, because changing it copies the whole
table.

A migration generated on MySQL 8.0.13 or later
[can fail on an earlier server](../../reference/adapters/database/mysql.md#configuration). When your
environments run MySQL on both sides of 8.0.13, set `null_sort_indexes = false` to keep
one schema.
