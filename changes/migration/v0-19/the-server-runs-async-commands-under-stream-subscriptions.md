---
table: server
order: 30
---
**The server runs async commands under stream subscriptions**

With `default_subscription_type = "stream"`, the server runs the handler of every command submitted for asynchronous processing.
In 0.18 a command was stored and never ran when a stream subscription read its stream category.
`domain.process()` can raise `TransactionError` or `ValidationError` for such a command.

---fix---

Upgrade the server with the application.
Submit again each command that never ran and is still needed.
Leave out the commands in a stream category that an event store subscription read, because 0.18 ran them and a second submission runs them twice.
Give a command a new idempotency key if it had one, because 0.18 recorded the old key as `success` and a repeat of that key is not queued.
Before the upgrade, remove any code that repeats the work of an async command that never ran.
See [Asynchronous commands](../../reference/server/subscription-types.md#stream-asynchronous-commands) for the two errors, and [StreamSubscription Options](../../reference/server/configuration.md#streamsubscription-options) for the settings that the command handlers of a stream category share.
