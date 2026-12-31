---
table: server
order: 330
---
**`[server.dlq]` needs a broker with dead-letter queues**

With `[server.dlq] enabled = true` and no configured broker that supports dead-letter queues, the engine raises `ConfigurationError` at startup.
`protean eventstore dlq replay` and `protean.testing.drain()` fail the same way. 0.18 started without the maintenance task and logged nothing.

---fix---

Set `enabled = false` under `[server.dlq]`, as a boolean without quotes, or configure a broker that supports dead-letter queues, such as `inline` or `redis`.
See [DLQ Maintenance](../../reference/configuration/index.md#dlq-maintenance).
