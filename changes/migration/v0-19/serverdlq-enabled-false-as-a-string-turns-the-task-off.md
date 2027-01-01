---
table: server
---
**`[server.dlq] enabled = "false"` as a string turns the task off**

The strings `"false"`, `"0"`, `"no"` and `"off"` turn the DLQ maintenance task off, in any letter case and with or without surrounding whitespace.
A string of only whitespace turns it off too.
In 0.18 each of these strings turned the task on when a configured broker supported dead-letter queues.
On the `redis` broker, that task deleted the entries older than their retention and raised the depth alert.
After the upgrade, those entries stay in the dead letter queues and the depth alert stops.

---fix---

To keep the task, set `enabled = true`.
When the value comes from an environment variable, set the variable to `true`.
See [DLQ Maintenance](../../reference/configuration/index.md#dlq-maintenance).
