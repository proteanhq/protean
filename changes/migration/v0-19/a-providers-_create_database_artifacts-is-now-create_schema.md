---
table: persistence
order: 210
---
**A provider's `_create_database_artifacts()` is now `create_schema()`**

Calling `_create_database_artifacts()` on a provider raises `AttributeError`.
`domain.setup_database()` calls `create_schema()` and skips an override under the old name.

---fix---

Rename a custom provider's override to `create_schema()`.
Call `domain.setup_database()` in place of the method on a provider.
