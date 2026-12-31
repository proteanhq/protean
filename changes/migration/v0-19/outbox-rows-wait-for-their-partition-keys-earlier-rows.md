---
section: true
order: 40
checklist: migrate-data
---
## Outbox rows wait for their partition key's earlier rows

A handler category that declares
[`sequential_by`](../../reference/server/sequential-by.md) gives each outbox row a
partition key. The outbox processor used to claim and publish each row on its
own. If a key's first row failed, its second row could still publish, and the
consumer saw the two events out of commit order.

The claim now groups partitioned rows by target broker, stream category,
partition key and priority lane. A row is claimed only when every earlier row
of its group has been published or discarded, or is claimed in the same call. An earlier
row holds the later ones while it is `pending`, `processing`, `failed` or
`abandoned`. Rows without a partition key are claimed as before.

### Add the `stream_category` column

The outbox table has a new `stream_category` column. The Unit of Work copies
it from the event's `metadata.domain.stream_category` when it writes a row. A
new index, `ix_outbox_hold_back`, backs the lookup of a row's earlier group
rows.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 have the
  column and the index.
- **Existing deployments**: Protean does not change an existing table. Add the
  column before you start 0.19, because every outbox query reads it. Then
  create the index.

The statements below use the default table name `outbox`.

=== "PostgreSQL"

    ```sql
    ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
    CREATE INDEX ix_outbox_hold_back
        ON outbox (target_broker, stream_category, partition_key, status);
    ```

    On a busy table, use `CREATE INDEX CONCURRENTLY` to avoid blocking
    writes. It does not run inside a transaction block.

=== "SQLite"

    ```sql
    ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
    CREATE INDEX ix_outbox_hold_back
        ON outbox (target_broker, stream_category, partition_key, status);
    ```

=== "SQL Server"

    ```sql
    ALTER TABLE outbox ADD stream_category VARCHAR(255);
    CREATE INDEX ix_outbox_hold_back
        ON outbox (target_broker, stream_category, partition_key, status);
    ```

=== "MySQL / MariaDB"

    ```sql
    ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
    CREATE INDEX ix_outbox_hold_back
        ON outbox (target_broker, stream_category, partition_key, status);
    ```

### Rows already in the outbox

Rows already in the outbox have a NULL `stream_category`. The claim treats
them as rows without a partition key: they are not held, and they do not hold
later rows.

To keep a key in order across the upgrade, fill the column on the rows that
are not yet published. Protean stores each row's metadata pickled, so plain
SQL cannot read the stream category out of it. Run this function once, with
0.19 installed and the server stopped. The function loads and saves rows, so
first [prepare the `target_broker` and `id` columns](#order-of-the-outbox-steps):

```python
--8<-- "reference/migration/v0-19/001/domain.py:fill"
```

It returns the number of rows it filled. Pass the provider name when the
outbox lives on a provider other than `default`. A row whose metadata has no
stream category is left NULL.

The fill also sets the column on `abandoned` rows, and a filled abandoned row
halts its key as soon as 0.19 starts (see the next section). That includes
every row the key gets after the upgrade. Before you run the fill, list the
abandoned rows that have a partition key, and retry or skip the ones you do not
want to halt their key:

```sql
SELECT id, partition_key, created_at, last_error
FROM outbox
WHERE status = 'abandoned' AND partition_key IS NOT NULL;
```

### A partition key can halt

A key whose earliest row is `abandoned` stops: none of its later rows publish
until you retry or skip that row. A key whose earliest row is `failed` waits
until the row's retry is due. When the row runs out of retries it becomes
`abandoned` and the key stops. Other keys, rows without a key, and the other
priority lane keep publishing.

The cleanup job no longer deletes abandoned rows that have a partition key,
since deleting one would let the key's later rows publish out of order.

To restart a halted key, either retry the abandoned row or skip it.
`protean outbox halted` lists the halted keys with the id of each one's abandoned
row. Retrying sends the row again with a fresh retry budget:

```bash
protean outbox retry <row id> --domain=my_domain
```

Skipping the row marks it `discarded` without sending it. The skipped row's
event is dropped for the row's target broker. The processor can then claim the
key's next row. The row stays in the table, with your reason in `last_error`,
until cleanup deletes it after `abandoned_retention_hours`:

```bash
protean outbox discard <row id> --reason "payload rejected by the broker" --domain=my_domain
```

Both commands refuse a row that is not `failed` or `abandoned`. See the
[`protean outbox` reference](../../reference/cli/data/outbox.md).

Two outbox methods changed with these commands:

- `Outbox.reset_for_retry()` now also sets `retry_count` back to 0, so a
  retried row gets the full number of attempts again. Code that called it and
  expected the count to carry over now sees 0. A row whose `max_retries` is 0
  gets `max_retries` 1, since the processor never claims a row with no
  attempts left.
- `OutboxRepository.cleanup_old_messages()` now also deletes discarded rows
  older than `abandoned_retention_hours`, and its result has a `discarded`
  count. `total` includes that count.

Do not delete an abandoned row to restart its key. Outbox reconciliation runs
when the server starts and can rebuild a deleted row of a recent event-sourced
aggregate's event as `pending`. The rebuilt row would then publish after the
key's later rows.
