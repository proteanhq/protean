---
section: true
order: 70
checklist: migrate-data
---
## The outbox and the processed-message marker store a text `id`

`Outbox` and `ProcessedMessage` now declare their own `id`: a `str` that holds
a generated UUID, on every `identity_type`. Its column is `VARCHAR(36)`. Before,
the column followed the domain's `identity_type`, and the `identity_strategy`
generated the value.

`Outbox.target_broker` no longer replaces a NULL with the default broker name.
Loading a row with a NULL `target_broker` raises `ValidationError`. The effect on
the server depends on `outbox.external_brokers`:

- **Not set:** The outbox processor claims rows for every broker. One row with a
  NULL `target_broker` stops the whole batch, and the server publishes none of
  its rows.
- **Set:** Each processor claims only the rows that name its broker. The server
  never publishes a row with a NULL `target_broker`, and the other rows still
  publish.

Loading a row with an `id` longer than 36 characters also raises
`ValidationError`. Such a row stops its whole batch under both settings.

### Who is affected

- **An outbox with rows that have no `target_broker`**, on any domain: Fill them
  before you start 0.19.
- **A domain with `identity_type = "integer"`**: Convert both `id` columns before
  you start 0.19. A new outbox row or marker fails to save until you do.
- **A domain with `identity_type = "uuid"`**: Convert both columns the same way.
  SQLite needs no conversion, because it does not enforce the length of the old
  `CHAR(32)` column.
- **A domain with `identity_type = "string"` and `identity_strategy =
  "function"`**: Give a new `id` to each row whose `id` is longer than 36
  characters. Loading such a row raises `ValidationError`.
- **Any other `string` domain**: The old `VARCHAR(255)` column holds the new ids,
  so it needs no conversion.
- **A database under schema migrations**, on any domain: `protean db migrate`
  writes an `alter_column` operation to `String(length=36)` for each `id` column
  of another type or length, also where no conversion is needed. See
  [schema migrations](#convert-the-id-columns-under-schema-migrations).

The statements below use the default table names. The `processed_message` table
exists only when a subscriber or projector sets `idempotent=True`. Leave out every
statement that names a table your database does not have, or the `_old` copy of
that table, because a script can stop at the first missing table. Stop the
server before you run them.

### Order of the outbox steps

1. Add the [`stream_category`](#add-the-stream_category-column) and
   [`unsent_messages`](#the-processed-message-marker-stores-unsent-messages)
   columns. On MariaDB and SQL Server without schema migrations, also set
   [`null_sort_indexes = false`](#identifier-columns-are-not-null-and-indexes-on-optional-fields-gain-a-sort-index),
   because 0.19 otherwise reads generated columns that the table lacks.
2. [Fill `target_broker`](#fill-target_broker).
3. [Replace each `id` longer than 36 characters](#replace-an-id-longer-than-36-characters).
4. [Convert the `id` columns](#convert-the-id-columns).
5. [Fill `stream_category`](#rows-already-in-the-outbox) on the rows that have a
   partition key.
6. Start 0.19.

### Fill `target_broker`

Run this statement on each database that has an outbox. When `[outbox] broker` is
set, write that name in place of `default`:

```sql
UPDATE outbox SET target_broker = 'default' WHERE target_broker IS NULL;
```

Run it before you start 0.19. At startup, the server reads the recent events of
the event-sourced aggregates on the `default` database. It adds an outbox row for
each event that has no row for the `[outbox] broker` name. A row with a NULL
`target_broker` does not count, so the server adds a second row and publishes the
event again. The `UPDATE` then fails on the unique index over `message_id` and
`target_broker`.

To repair the table, stop the server, delete one row of each pair, and run the
`UPDATE` again. When `[outbox] broker` is set, write that name in place of
`default` in both statements. They keep the published row of a pair:

```sql
DELETE FROM outbox
WHERE target_broker IS NULL
  AND message_id IN (
    SELECT message_id FROM (
        SELECT message_id FROM outbox
        WHERE target_broker = 'default' AND status = 'published'
    ) AS named);
DELETE FROM outbox
WHERE target_broker = 'default'
  AND message_id IN (
    SELECT message_id FROM (
        SELECT message_id FROM outbox WHERE target_broker IS NULL
    ) AS unnamed);
```

### Convert the `id` columns

On a new table, or a table you converted, there is nothing to do. The SQLite
statements copy the `stream_category` and `unsent_messages` columns, so add both
columns first.

=== "PostgreSQL"

    ```sql
    ALTER TABLE outbox
        ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
    ALTER TABLE processed_message
        ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
    ```

=== "MySQL / MariaDB"

    ```sql
    ALTER TABLE outbox MODIFY id VARCHAR(36) NOT NULL;
    ALTER TABLE processed_message MODIFY id VARCHAR(36) NOT NULL;
    ```

=== "SQL Server"

    Find each table's primary key and `UNIQUE` constraint names in
    `sys.key_constraints`. On an `integer` domain, `id` is an `IDENTITY` column,
    which cannot change to text, so these statements copy the ids to a new
    column. SQL Server writes a `uniqueidentifier` in upper case and Protean
    writes a UUID in lower case, so the `UPDATE` lowers those ids and keeps the
    case of every other id. Run the statements for `outbox`, then for
    `processed_message`, in a client that reads `GO`, such as `sqlcmd`:

    ```sql
    ALTER TABLE outbox DROP CONSTRAINT <primary_key_name>;
    ALTER TABLE outbox DROP CONSTRAINT <unique_name>;
    ALTER TABLE outbox ADD new_id VARCHAR(36);
    GO
    UPDATE outbox SET new_id = CASE
        WHEN SQL_VARIANT_PROPERTY(id, 'BaseType') = 'uniqueidentifier'
        THEN LOWER(CAST(id AS VARCHAR(36)))
        ELSE CAST(id AS VARCHAR(36)) END;
    ALTER TABLE outbox ALTER COLUMN new_id VARCHAR(36) NOT NULL;
    ALTER TABLE outbox DROP COLUMN id;
    GO
    EXEC sp_rename 'outbox.new_id', 'id', 'COLUMN';
    GO
    ALTER TABLE outbox ADD PRIMARY KEY (id);
    ALTER TABLE outbox ADD UNIQUE (id);
    ```

=== "SQLite"

    SQLite cannot change a column's type, so rebuild both tables.

    1. Drop the indexes and rename the tables:

        ```sql
        DROP INDEX IF EXISTS ix_outbox_active;
        DROP INDEX IF EXISTS ix_outbox_active_nl;
        DROP INDEX IF EXISTS ix_outbox_correlation_id;
        DROP INDEX IF EXISTS ix_outbox_correlation_id_nl;
        DROP INDEX IF EXISTS ix_outbox_hold_back;
        DROP INDEX IF EXISTS ix_outbox_hold_back_nl;
        DROP INDEX IF EXISTS uq_outbox_message_id_target_broker;
        DROP INDEX IF EXISTS uq_processed_message_message_id_handler;
        ALTER TABLE outbox RENAME TO outbox_old;
        ALTER TABLE processed_message RENAME TO processed_message_old;
        ```

    2. Run `protean db setup`, so Protean creates both tables and their indexes.
    3. Copy the rows, and drop the old tables:

        ```sql
        INSERT INTO outbox (
            id, message_id, stream_name, type, data, metadata_, created_at,
            published_at, retry_count, last_processed_at, last_error, status,
            max_retries, next_retry_at, locked_until, locked_by, sequence_number,
            correlation_id, causation_id, partition_key, stream_category, priority,
            target_broker, _version)
        SELECT
            CAST(id AS TEXT), message_id, stream_name, type, data, metadata_, created_at,
            published_at, retry_count, last_processed_at, last_error, status,
            max_retries, next_retry_at, locked_until, locked_by, sequence_number,
            correlation_id, causation_id, partition_key, stream_category, priority,
            target_broker, _version
        FROM outbox_old;
        INSERT INTO processed_message (
            id, message_id, handler, processed_at, unsent_messages, _version)
        SELECT
            CAST(id AS TEXT), message_id, handler, processed_at, unsent_messages, _version
        FROM processed_message_old;
        DROP TABLE outbox_old;
        DROP TABLE processed_message_old;
        ```

### Convert the `id` columns under schema migrations

Run steps 2 and 3 of [the outbox steps](#order-of-the-outbox-steps) first,
because an `id` that is too long can stop the migration. Then run
`protean db migrate` and `protean db upgrade`, which add the columns of step 1
and convert `id`. Then run step 5.

On SQL Server, the generated `alter_column` fails on every `identity_type`,
because the primary key depends on `id`. Replace the operation for each table
with the SQL Server statements above. Put each batch in its own
`op.execute(...)` call, without `GO`.

### Replace an `id` longer than 36 characters

Only a domain with `identity_type = "string"` can hold such an id. No other table refers to these ids, so a row can take a new one.

=== "PostgreSQL"

    ```sql
    UPDATE outbox SET id = gen_random_uuid()::text WHERE length(id) > 36;
    UPDATE processed_message SET id = gen_random_uuid()::text
        WHERE length(id) > 36;
    ```

=== "MySQL / MariaDB"

    ```sql
    UPDATE outbox SET id = UUID() WHERE CHAR_LENGTH(id) > 36;
    UPDATE processed_message SET id = UUID() WHERE CHAR_LENGTH(id) > 36;
    ```

=== "SQL Server"

    ```sql
    UPDATE outbox SET id = LOWER(NEWID()) WHERE LEN(id) > 36;
    UPDATE processed_message SET id = LOWER(NEWID()) WHERE LEN(id) > 36;
    ```

=== "SQLite"

    ```sql
    UPDATE outbox SET id = lower(hex(randomblob(16))) WHERE length(id) > 36;
    UPDATE processed_message SET id = lower(hex(randomblob(16)))
        WHERE length(id) > 36;
    ```
