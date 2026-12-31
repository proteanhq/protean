---
table: persistence
order: 130
---
**Deleting an absent cache or database raises `KeyError`**

`del domain.caches[name]` or `del domain.databases[name]` for a name that is not configured raises `KeyError` naming the key.

---fix---

Use `pop()` with a default, as in `domain.caches.pop("reporting", None)` or `domain.databases.pop("analytics", None)`.
