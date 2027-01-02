---
table: server
---
**An outbox that nothing reads raises `ConfigurationError`**

`init()` raises when the outbox is on, `default_subscription_type` is not `"stream"`, no handler uses a stream subscription and `external_brokers` lists no configured broker.
In 0.18 `enable_outbox = true` with an `event_store` default always raised.
That combination now works when a handler uses a stream subscription or `external_brokers` names a broker.

---fix---

Set `enabled = false` under `[outbox]` and delete `enable_outbox`.
To keep the outbox, set `subscription_type = "stream"` on a handler or name a broker in `external_brokers`.
