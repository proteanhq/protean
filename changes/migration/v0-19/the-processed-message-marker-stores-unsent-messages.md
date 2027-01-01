---
section: true
order: 60
checklist: migrate-data
---
## The processed-message marker stores unsent messages

The marker of a subscriber or projector with `idempotent=True` now also
[stores the broker messages that it published](../../reference/guarantees.md#exactly-once-effect), so
a redelivery sends the messages of a failed send. Before, the next delivery skipped the
subscriber or projector and the messages were lost.

The `processed_message` table gains a nullable `unsent_messages` column. A
deployment that uses `idempotent=True` needs the column before it runs the new
version. On a database under schema migrations, run these before you deploy:

```bash
$ protean db migrate -m "store unsent messages on the marker" --domain=my_domain
$ protean db upgrade --domain=my_domain
```

On a database without schema migrations, `protean db setup` creates the
`processed_message` table with the column when the table is missing. It leaves
an existing table untouched, so add the column to an existing table yourself:

```sql
ALTER TABLE processed_message ADD COLUMN unsent_messages JSON;
```

The column is `JSON` on PostgreSQL, SQLite, MySQL and MariaDB, and
`NVARCHAR(max) NULL` on SQL Server, where the statement is
`ALTER TABLE processed_message ADD unsent_messages NVARCHAR(max) NULL`.
