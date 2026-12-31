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

The last key, `id`, says nothing about commit order. It only makes the order
the same on every run when the other three keys tie.

The Unit of Work now writes `sequence_number` on every outbox row. It holds
the event's position within its commit: 0 for the first event, 1 for the
next, and so on. Each database provider has its own outbox table, and the
count starts at 0 for each provider in the commit. Within a provider, the Unit
of Work numbers events one aggregate at a time, each aggregate's events in the
order it raised them. When two rows share a
`created_at`, the row with the lower number is claimed first. Every outbox row
written for one event (the internal row and one row per external broker)
carries the same number. At startup, a sweep rebuilds lost outbox rows from the
event store. The sweep numbers the rebuilt rows in event store order.

### When can the claim order differ from commit order?

`created_at` is the time the Unit of Work built the row, just before the
commit. One aggregate's events go out in commit order, because a second commit
on that aggregate has to load it after the first commit finished. Rows of
different aggregates go out in the order their rows were built, which can
differ from the order their commits finished.

The claim order can also differ from commit order in these cases:

- A higher-priority message is claimed ahead of an earlier lower-priority one.
- A retried row, or a second worker, publishes events out of order. This
  does not apply to a category partitioned with `sequential_by`: a later row
  of a key waits until the key's earlier rows have published (see
  [below](#outbox-rows-wait-for-their-partition-keys-earlier-rows)).
- `created_at` comes from the clock of the host that wrote the row. If two
  hosts' clocks disagree, or a clock steps back, a later commit can get an
  earlier `created_at` and be claimed first.
- On a SQL Server outbox table created before 0.19 and not converted,
  `created_at` is a `DATETIME`, which rounds to about 3 milliseconds. When two
  commits write rows in the same rounding step, their rows share a
  `created_at`. Each commit numbers its events from 0, so the rows of the two
  commits can interleave. See
  [SQL Server stores a `datetime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2).

### Rows written before the upgrade

Rows already in the outbox have a NULL `sequence_number`. They are ordered by
`created_at` first, like every other row. Among rows with the same
`created_at`, a NULL `sequence_number` sorts after every number, on the
in-memory adapter and every SQL database.

To place NULLs the same way everywhere, an ascending sort on a nullable column
now puts NULLs last on SQLite, MySQL, MariaDB and SQL Server, and a descending
sort puts them first. PostgreSQL and the in-memory adapter already did this.
The rule applies to every repository query that orders by a nullable field, not
only to the outbox. If a query relied on NULLs coming first in an ascending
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
