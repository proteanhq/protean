---
table: server
order: 320
---
**An invalid `[server.dlq]` value raises `ConfigurationError`**

With `[server.dlq] enabled = true` and an invalid value in the section, the engine raises `ConfigurationError` when it starts.
A `dlq` value that is not a table always raises it.
An `enabled` value that is not a boolean or an accepted string, such as `0`, `1` or `None`, always raises it too.
In 0.18 the engine started, with or without the maintenance task.
With a zero or negative `retention_hours`, that task could delete a dead letter queue entry of any age on the Redis broker.
`protean eventstore dlq replay` fails with the same error, and the position stays exhausted.

---fix---

Correct the key that the message names.
[DLQ Maintenance](../../reference/configuration/index.md#dlq-maintenance) lists the values that raise.
To run without a callback, remove `alert_callback`.
To run the task, set `enabled = true`.
To run without it, set `enabled = false`.
Before you start a task that 0.18 left off, check `retention_hours` and each handler's `dlq_retention_hours`.
The first maintenance cycle deletes the entries older than the retention of their stream.
