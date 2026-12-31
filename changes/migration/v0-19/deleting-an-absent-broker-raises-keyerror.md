---
table: server
order: 50
---
**Deleting an absent broker raises `KeyError`**

`del domain.brokers[name]` for a name that is not configured raises `KeyError` naming the key, before and after `domain.init()`.

---fix---

Use `pop()` with a default, as in `domain.brokers.pop("notifications", None)`.
