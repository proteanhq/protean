---
table: server
---
**`process()` refuses an async command that cannot reach its handler**

`domain.process()` raises `ConfigurationError` for an asynchronous command when its handler uses a stream subscription and the outbox is off.
Protean does not store the command.
The error also covers `asynchronous=True` in a domain with `command_processing = "sync"`, where 0.18 ran the handler in the calling process.

---fix---

Set `enabled = true` under `[outbox]`, or submit the command with `asynchronous=False`.
To keep the outbox off and run the command after the caller's commit, set `subscription_type = "event_store"` on its handler.
