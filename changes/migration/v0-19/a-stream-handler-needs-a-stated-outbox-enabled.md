---
table: server
---
**A stream handler needs a stated `[outbox] enabled`**

`init()` raises `ConfigurationError` when a handler uses a stream subscription and no setting turns the outbox on or off.
In 0.18 the domain initialized. The handler ran under synchronous processing and never ran under asynchronous processing.
`enabled = false` also raises when the handler's messages are asynchronous.

---fix---

Set `enabled = false` under `[outbox]` to keep running without an outbox when every stream handler's messages are synchronous.
`command_processing = "sync"` makes them synchronous for a command handler, and `event_processing = "sync"` for an event handler, projector or process manager.
When a stream handler's messages are asynchronous, set `enabled = true` under `[outbox]`, and create the outbox tables with `protean db setup`.
On a database under migrations, run `protean db migrate` and `protean db upgrade`.
With `enabled = true` and `event_processing = "sync"`, a running server runs each stream event handler, projector and process manager a second time for the same event.
To read the event store instead, set `subscription_type = "event_store"` on the handler.
When the handler's `subscription_config` holds `subscription_type`, change it there, because it overrides the option.
For a command handler, set the type on the first handler registered for its stream category.
The type has no effect on a process manager with `sequential_by` when the default broker partitions streams, as the `redis` broker does. Such a process manager always reads streams.
The [`outbox` reference](../../reference/configuration/index.md#outbox) lists what each value does.
