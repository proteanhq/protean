---
table: server
order: 260
---
**Broker `ensure_connection()` is now `reconnect()`**

A call to `domain.brokers[name].ensure_connection()` raises `AttributeError`.
The `Broker` service has no public `reconnect()` either.

---fix---

Drop the call, because the service [reconnects and retries](../../reference/adapters/broker/index.md#error-handling) by itself.
A custom adapter implements `reconnect()` in place of `_ensure_connection()`.
