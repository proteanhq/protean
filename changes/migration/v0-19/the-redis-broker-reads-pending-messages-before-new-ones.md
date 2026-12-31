---
table: server
order: 190
---
**The Redis broker reads pending messages before new ones**

A nacked or reclaimed message comes back on the next tick, before new messages.
Code that reads and never acks gets the same pending messages back once `limit` or more are pending.

---fix---

Ack each message after you handle it.
Fix a failing dead-letter publish, because `messages_per_tick` or more pending messages then stop new-message handling.
The [Redis broker reference](../../reference/adapters/broker/redis.md#capabilities) gives the order.
