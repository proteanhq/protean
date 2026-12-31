---
table: persistence
order: 190
---
**A provider's `is_alive()` is now `ping()`**

Calling `is_alive()` on a provider raises `AttributeError`.

---fix---

Call `ping()`, as in `domain.databases["default"].ping()`.
A custom provider renames its method.
`is_alive()` on a process or a thread is unchanged.
