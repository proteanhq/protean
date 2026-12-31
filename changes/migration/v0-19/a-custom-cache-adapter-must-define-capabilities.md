---
table: adapter-authors
order: 10
---
**A custom cache adapter must define `capabilities`**

`Domain.init()` raises `ConfigurationError` for a cache adapter class that does not define the `capabilities` property.

---fix---

Add a `capabilities` property that returns `CacheCapabilities.LOCAL` for an in-process cache or `CacheCapabilities.DISTRIBUTED` for a shared one.
See [`BaseCache` is replaced by three cache protocols](#basecache-is-replaced-by-three-cache-protocols).
