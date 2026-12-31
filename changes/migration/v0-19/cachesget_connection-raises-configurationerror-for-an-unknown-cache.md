---
table: server
order: 370
---
**`Caches.get_connection()` raises `ConfigurationError` for an unknown cache**

`domain.caches.get_connection()` and `domain.connection_for()` on a cache-backed projection raise `ConfigurationError` for an unknown cache name.

---fix---

Catch `ConfigurationError` in place of `AssertionError`.
Correct the cache name, or add a `[caches.<name>]` table to the domain configuration.
See the [cache interface](../../reference/adapters/cache/index.md#interface).
