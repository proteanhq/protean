---
table: persistence
order: 240
---
**A provider's `pool_stats()` is now `health().pool`**

Calling `pool_stats()` on a database raises `AttributeError`.
A custom database adapter must implement `health()`.

---fix---

Read `domain.databases[name].health().pool`, whose keys the [service table](../../reference/adapters/database/index.md#database-service) lists.
It is `None` for a database without a pool.
A custom adapter implements `health()` and returns a `DatabaseHealth`.
