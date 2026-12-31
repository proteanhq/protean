---
table: server
order: 310
---
**A handler's DLQ overrides take effect**

With `[server.dlq] enabled = true`, the maintenance task uses a handler's `dlq_retention_hours` and `dlq_alert_threshold`, where 0.18 used the `[server.dlq]` values.
A shorter retention deletes older entries in the first cycle after the upgrade.
With or without `[server.dlq]`, a value that is not a positive integer raises `ConfigurationError` when the engine starts.

---fix---

Before you upgrade, check both keys in each handler's `subscription_config`, and in the `[server.subscriptions.<HandlerName>]` section of each event handler, projector and process manager.
Write each value as an integer, because a value from an environment variable is a string and raises.
Remove a key to keep the `[server.dlq]` value.
See [DLQ Maintenance](../../reference/configuration/index.md#dlq-maintenance).
