---
table: server
---
**`[server.dlq] enabled = "false"` as a string turns the task off**

The strings `"false"`, `"0"`, `"no"` and `"off"` stop the DLQ maintenance task, in any letter case.
In 0.18 each of them started the task, which deleted the entries older than `retention_hours`.
After the upgrade, old entries stay in the dead letter queues and the depth alert stops.

---fix---

To keep the task, set `enabled = true`.
When the value comes from an environment variable, set the variable to `true`.
See [DLQ Maintenance](../../reference/configuration/index.md#dlq-maintenance).
