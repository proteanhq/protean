---
table: server
order: 160
---
**Broker `health_stats()` is now `health()`**

Calling `health_stats()` on `domain.brokers[name]` fails.
The two Redis brokers count `total_messages` on fewer streams.

---fix---

Call `domain.brokers[name].health()`.
It returns the same keys, which [Health Checks](../../reference/adapters/broker/index.md#health-checks) lists.
A custom adapter implements `health()` and returns a `BrokerHealth` record in place of a dict.
