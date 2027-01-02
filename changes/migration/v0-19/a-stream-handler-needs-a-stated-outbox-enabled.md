---
table: server
---
**A stream handler needs a stated `[outbox] enabled`**

`init()` raises `ConfigurationError` when a handler uses a stream subscription and no setting turns the outbox on or off.
In 0.18 the domain initialized, and under asynchronous processing the handler never ran.
`enabled = false` also raises when the handler's messages are asynchronous.

---fix---

Set `enabled = true` under `[outbox]`, and create the outbox tables with `protean db setup`.
On a database under migrations, run `protean db migrate` and `protean db upgrade`.
In a domain with `event_processing = "sync"` and `command_processing = "sync"`, set `enabled = false` under `[outbox]` to keep running without an outbox.
To read the event store instead, set `subscription_type = "event_store"` on the handler.
The [`outbox` reference](../../reference/configuration/index.md#outbox) lists what each value does.
