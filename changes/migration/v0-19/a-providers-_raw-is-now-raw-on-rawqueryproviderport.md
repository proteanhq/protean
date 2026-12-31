---
table: adapter-authors
order: 170
---
**A provider's `_raw()` is now `raw()` on `RawQueryDatabasePort`**

Protean no longer calls a provider's `_raw()`.
A provider class that subclasses `RawQueryDatabasePort` without defining `raw()` raises `ConfigurationError` that names `raw` when the domain loads it.

---fix---

In a provider that declares `RAW_QUERIES`, subclass `RawQueryDatabasePort` and rename `_raw(query, data=None)` to `raw(query, data=None)`.
