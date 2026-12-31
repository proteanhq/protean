---
section: true
order: 80
checklist: migrate-data
---
## SQL Server stores a `datetime` as `DATETIME2` {#sql-server-stores-datetime-as-datetime2}

On SQL Server, a `datetime` field used to map to a `DATETIME` column, which
rounds to increments of about 3 milliseconds. Protean writes
microsecond-precision timestamps, so two values written less than 3 ms apart
could read back equal, and a value read back could differ from the one written.

A `datetime` field now maps to `DATETIME2`, which keeps 100-nanosecond steps.
`date` fields still map to `DATE`. Other databases are unchanged.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get
  `DATETIME2` columns.
- **Existing deployments**: Protean does not change an existing table, so its
  columns stay `DATETIME` and keep rounding. Convert them.

The column that matters most is the outbox's `created_at`. The outbox processor
claims rows in `created_at` order. So when SQL Server rounds `created_at`, the
processor can publish the events of two commits interleaved
(see [When can the claim order differ from commit order?](#when-can-the-claim-order-differ-from-commit-order)).

### Convert a column

```sql
ALTER TABLE <table> ALTER COLUMN <column> DATETIME2 NULL;
```

Write `NULL` for an optional field and `NOT NULL` for a required one.
`ALTER COLUMN` sets the column's nullability to what the statement says, and
makes it nullable when the statement says nothing.

SQL Server refuses to alter a column that an index or a constraint uses. Drop
an index with `DROP INDEX <index> ON <table>` and create it again after the
`ALTER`. A `datetime` field with `unique=True` has a `UNIQUE` constraint with a name
SQL Server generated. Find the name in `sys.key_constraints`, drop it with
`ALTER TABLE <table> DROP CONSTRAINT <name>`, and add it back with
`ALTER TABLE <table> ADD UNIQUE (<column>)` after the `ALTER`.

### Convert the outbox

All five outbox timestamps are nullable, and `ix_outbox_active` uses
`created_at`. The statements below use the default table name `outbox`:

```sql
DROP INDEX IF EXISTS ix_outbox_active ON outbox;
ALTER TABLE outbox ALTER COLUMN created_at DATETIME2 NULL;
ALTER TABLE outbox ALTER COLUMN published_at DATETIME2 NULL;
ALTER TABLE outbox ALTER COLUMN last_processed_at DATETIME2 NULL;
ALTER TABLE outbox ALTER COLUMN next_retry_at DATETIME2 NULL;
ALTER TABLE outbox ALTER COLUMN locked_until DATETIME2 NULL;
CREATE INDEX ix_outbox_active
    ON outbox (status, priority DESC, created_at, sequence_number);
```

The statements above also do the
[`ix_outbox_active` rebuild](#rebuild-ix_outbox_active) for SQL Server.

Rows already in the table keep the point in time `DATETIME` stored, but they
can read back with different microseconds. `DATETIME` stores steps of 1/300
second, and `DATETIME2` shows them in full, so `.123` reads back as `.123333`.
Code that compares against a timestamp it read before the conversion no longer
finds a match.

The `processed_message` table records the messages each handler has handled.
Its `processed_at` column also stays `DATETIME`. Convert it the same way, with
`ALTER TABLE processed_message ALTER COLUMN processed_at DATETIME2 NULL`. Until
then, the cutoff for removing old records can be off by up to 3 ms.
