---
table: persistence
order: 220
---
**A provider's `_drop_database_artifacts()` is now `drop_schema()`**

Calling `_drop_database_artifacts()` on a provider raises `AttributeError`.
`domain.drop_database()` calls `drop_schema()` and skips an override under the old name.

---fix---

Rename a custom provider's override to `drop_schema()`.
Call `domain.drop_database()` in place of the method on a provider.
