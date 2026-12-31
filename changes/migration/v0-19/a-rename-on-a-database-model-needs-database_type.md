---
table: persistence
order: 700
---
**A rename on a database model needs `database_type`**

A database model that declares `name = sa.Column("full_name")` or `name = "full_name"` with `database_type` unset raises `IncorrectUsageError`.
The message names the model, the attribute and `database_type`.

---fix---

Set `database_type` to the database type the rename serves.
See the [rename forms](../../reference/domain-elements/element-bases.md#renamed-columns).
