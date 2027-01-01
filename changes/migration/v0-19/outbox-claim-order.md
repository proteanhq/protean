---
section: true
order: 30
checklist: migrate-data
---
## Outbox claim order

The outbox processor used to claim rows by priority alone. Rows of the same
priority came back in whatever order the database returned them, so on
PostgreSQL one aggregate's events could be published out of commit order.

`claim_batch` and `find_unprocessed` now order rows by:

1. `priority`, highest first.
2. `created_at`, oldest first.
3. `sequence_number`, lowest first.
4. `id`, lowest first.

The Unit of Work now writes [`sequence_number`](../../reference/guarantees.md#outbox-ordering) on every outbox row. It holds the
event's position within its commit.

### When can the claim order differ from commit order?

One aggregate's events go out in commit order. Rows of different aggregates go out in the
order their rows were built. [Outbox ordering](../../reference/guarantees.md#outbox-ordering) lists each case where the claim order
differs from commit order.

A SQL Server outbox table created before 0.19 rounds `created_at` to about 3 milliseconds,
so the rows of two commits can interleave. To prevent this, convert the column as
[SQL Server stores a `datetime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2)
describes.

### Rows written before the upgrade

Rows already in the outbox have a NULL `sequence_number`. Among rows with the same
`created_at`, they sort after the rows that have a number.

On the SQL databases and the in-memory adapter, a repository query that orders by a
nullable field now [places NULLs by one rule](../../reference/adapters/database/index.md#sort-order-of-empty-fields). PostgreSQL
and the in-memory adapter already followed it. If a query relied on NULLs coming first in an ascending
sort on SQLite, MySQL, MariaDB or SQL Server, the query now gets them last.

### Rebuild `ix_outbox_active`

The partial polling index `ix_outbox_active` now covers the claim order:
`status`, `priority DESC`, `created_at`, `sequence_number`.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get the
  new index. A schema you manage yourself, with Alembic or by hand, needs the
  rebuild below.
- **Existing deployments**: Protean does not change an existing table's
  indexes. Claims work without the rebuild, but the old index does not cover
  the new sort. Drop and recreate the index once.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, a 0.19 outbox table
also has the sort index `ix_outbox_active_nl`. The statements below leave it
out. A generated migration adds it, as
[Identifier columns are NOT NULL, and indexes on optional fields gain a sort index](#identifier-columns-are-not-null-and-indexes-on-optional-fields-gain-a-sort-index)
describes.

The statements below use the default table name `outbox`.

=== "PostgreSQL"

    ```sql
    DROP INDEX IF EXISTS ix_outbox_active;
    CREATE INDEX ix_outbox_active
        ON outbox (status, priority DESC, created_at, sequence_number)
        WHERE status IN ('pending', 'failed');
    ```

    On a busy table, use `DROP INDEX CONCURRENTLY` and
    `CREATE INDEX CONCURRENTLY` to avoid blocking writes. Neither runs inside
    a transaction block.

=== "SQLite"

    ```sql
    DROP INDEX IF EXISTS ix_outbox_active;
    CREATE INDEX ix_outbox_active
        ON outbox (status, priority DESC, created_at, sequence_number)
        WHERE status IN ('pending', 'failed');
    ```

=== "SQL Server (full index)"

    Protean builds a full index on SQL Server, without the `WHERE` filter.

    ```sql
    DROP INDEX IF EXISTS ix_outbox_active ON outbox;
    CREATE INDEX ix_outbox_active
        ON outbox (status, priority DESC, created_at, sequence_number);
    ```

=== "MySQL / MariaDB (full index)"

    MySQL and MariaDB have no partial indexes, so Protean builds a full
    index there.

    ```sql
    DROP INDEX ix_outbox_active ON outbox;
    CREATE INDEX ix_outbox_active
        ON outbox (status, priority DESC, created_at, sequence_number);
    ```
