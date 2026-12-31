---
table: fields
order: 340
---
**A unique value object needs required, plain fields**

`domain.init()` raises `IncorrectUsageError`, on every database, for a value object field with `unique=True` when a field of the value object accepts `None`, holds a collection or another value object, or is annotated `str` with no `max_length`.
SQL databases now enforce the uniqueness, as [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint) describes.

---fix---

Make each field that [the rule](../../reference/fields/arguments.md#unique) names required, and give each `str` one a `max_length`.
Or move the fields that identify the value into a value object of their own.
For an existing table, follow the steps in that section.
