---
table: server
order: 240
---
**Broker `redis_instance` is replaced by `get_connection()`**

Reading `redis_instance` on `domain.brokers[name]` raises `AttributeError`.

---fix---

Call `domain.brokers[name].get_connection()`.
See [Native client](../../reference/adapters/broker/index.md#native-client) for what each broker returns.
