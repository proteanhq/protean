---
table: persistence
order: 720
---
**A string attribute on a SQLAlchemy model is refused**

A model with a SQLAlchemy `database_type` that declares a class attribute such as `name = "full_name"` raises `IncorrectUsageError`.
The message names the model and the `sa.Column("full_name")` form.

---fix---

Remove the string attribute, or rename the column with `name = sa.Column("full_name")`.
