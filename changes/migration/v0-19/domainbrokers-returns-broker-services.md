---
table: server
order: 140
---
**`domain.brokers` returns `Broker` services**

Reading an adapter-only attribute such as `redis_instance` or `conn_info` on `domain.brokers[name]` fails.

---fix---

Call the methods of the `Broker` service, such as [`publish`](../../reference/adapters/broker/index.md#publishing-messages) and the [dead letter queue methods](../../reference/adapters/broker/index.md#dead-letter-queues).
For the Redis client, call [`get_connection()`](../../reference/adapters/broker/index.md#native-client).
A broker adapter subclasses `BrokerPort` and implements the public methods (`publish`, `read`, `ack` and the rest) in place of the underscore hooks.
