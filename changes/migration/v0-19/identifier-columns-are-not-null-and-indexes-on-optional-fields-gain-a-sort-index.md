---
section: true
order: 340
checklist: migrate-data
---
## Identifier columns are NOT NULL, and indexes on optional fields gain a sort index

SQLite, MySQL, MariaDB and SQL Server sort NULL before every other value.
Protean places empty fields last in ascending order, so it puts a key before
each sort column that can hold NULL. A plain index does not hold that key, so
the database sorted the rows itself and read no index. Two schema changes let
an index serve these sorts.

The SQL adapter now declares each identifier column NOT NULL. A sort on the
identifier needs no key and reads the primary key. PostgreSQL, MySQL, MariaDB
and SQL Server already stored a primary key as NOT NULL, so only SQLite
tables change.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, each declared
`Index` that covers an optional field gains a second index. Its name is the
declared index's name with an `_nl` suffix, such as `ix_order_placed_at_nl`.
Protean shortens a name that is longer than the database allows and ends it
with a hash of the full name. MySQL and MariaDB allow 64 characters. The second
index puts each optional column's key before the column. SQLite and MySQL hold
the key in the index. MariaDB and SQL Server hold it in a generated column
named `_nl_<column>`. Protean maps no field to the generated column, so entities
and `to_dict()` leave it out. A raw `SELECT *` on the table returns it. The
declared index stays, and filters keep reading it. PostgreSQL gets no second
index. Protean leaves out a sort index that would pass the database's key
limits: 3072 bytes or 16 key parts on MySQL and MariaDB, and 1700 bytes or 32
key columns on SQL Server. A sort on that index's fields then sorts the
matching rows. Protean builds no second index on MySQL before 8.0.13. The
server sorts the matching rows itself. `protean schema render --indexes`
renders the declared indexes only, with no sort index and no generated column.

The outbox table follows the same rule. Its `ix_outbox_active`,
`correlation_id` and `ix_outbox_hold_back` indexes cover optional fields, so
the outbox gains three sort indexes, and on MariaDB and SQL Server the
generated columns they read. Each outbox insert and status update writes them.

```toml
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///app.db"
null_sort_indexes = false
```

Set `null_sort_indexes = false` on a database to build only the declared
indexes and no generated columns. Sorts return the same order either way. On a
database that already has sort indexes, the next generated migration drops
them, and on MariaDB and SQL Server it drops the generated columns too. On
SQLite, a table that declares an `Index.from_sql` without a `name` keeps its
sort indexes, and you drop them by hand.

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
table. Protean writes no NULL identifier, so only raw SQL can store one in that
column. A table created on 0.19 refuses a NULL identifier.

A migration carries the sort-index DDL of the MySQL server that generated it.
The migration fails on MySQL before 8.0.13 when it contains a functional index.
Schema autogenerate proposes adding sort indexes after an upgrade from MySQL
before 8.0.13 to 8.0.13 or later. It proposes removing existing sort indexes
when the server reports a version before 8.0.13. Set
`null_sort_indexes = false` to keep one schema when environments run MySQL on
both sides of 8.0.13.
