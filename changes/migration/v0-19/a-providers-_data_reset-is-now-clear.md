---
table: persistence
order: 200
---
**A provider's `_data_reset()` is now `clear()`**

Calling `_data_reset()` on a provider raises `AttributeError`.
`DomainFixture` and the `test_domain` fixture call the new name.

---fix---

Call `clear()` on each database in `domain.databases.values()`.
A custom provider renames its method.
