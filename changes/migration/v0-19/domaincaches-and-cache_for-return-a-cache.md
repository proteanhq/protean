---
table: server
order: 70
---
**`domain.caches` and `cache_for()` return a `Cache`**

`isinstance(domain.caches[<name>], RedisCache)` is false, and adapter attributes such as `.r` are absent.
The same holds for `domain.cache_for(Projection)`.

---fix---

Get the native client with `cache.get_connection()` and the adapter with `cache._adapter`.
Pass `ttl` to `add` or `set_ttl` per call.
The [cache interface](../../reference/adapters/cache/index.md#interface) lists the methods.
