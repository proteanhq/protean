---
table: server
order: 80
---
**`flush_all()` is now `clear()`**

Calling `flush_all()` on a cache or a cache adapter raises `AttributeError`.

---fix---

Call `clear()`, as in `domain.cache_for(OrderSummary).clear()`.
A custom cache adapter implements `clear()`.
See the [cache interface](../../reference/adapters/cache/index.md#interface).
