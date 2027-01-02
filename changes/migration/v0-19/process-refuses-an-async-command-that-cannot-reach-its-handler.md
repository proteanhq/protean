---
table: server
---
**`process()` refuses an async command that cannot reach its handler**

`domain.process()` raises `ConfigurationError` for an asynchronous command when a stream subscription reads its stream category and the outbox is off.
The first command handler registered for the category chooses the subscription.
When the calling process has no command handler for the category, its server configuration chooses the subscription.
Protean does not store the command.
The error also covers `asynchronous=True` in a domain with `command_processing = "sync"`, where 0.18 ran the handler in the calling process.

---fix---

Set `enabled = true` under `[outbox]`, or submit the command with `asynchronous=False` when its handler is registered in the calling process.
To keep the outbox off and run the command after the caller's commit, set `subscription_type = "event_store"` where the error says.
