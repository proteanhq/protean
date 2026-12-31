---
table: adapter-authors
order: 180
---
**A provider's `__database__` is now `database_type`**

Protean reads `database_type` on a provider to match a repository or database model registered with `database_type="..."`.
A custom provider that sets only `__database__` no longer matches them.

---fix---

Rename the class attribute `__database__` to `database_type`.
Code that reads `__database__` on a provider reads `database_type`.
