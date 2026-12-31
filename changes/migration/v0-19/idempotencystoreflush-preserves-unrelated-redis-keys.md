---
table: server
order: 90
---
**`IdempotencyStore.flush()` preserves unrelated Redis keys**

After `IdempotencyStore.flush()`, other keys remain in the Redis database.

---fix---

Delete unrelated keys separately, or clear the whole database with your own Redis client.
The [`idempotency` reference](../../reference/configuration/index.md#idempotency) names the prefix that `flush()` deletes.
