---
table: server
order: 270
---
**Broker `close()` is called through `domain.brokers.close()`**

A call to `domain.brokers[name].close()` raises `AttributeError`.

---fix---

Call [`domain.brokers.close()`](../../reference/adapters/broker/index.md#native-client).
A custom adapter still implements `close()`, and the `BrokerPort` default does nothing.
