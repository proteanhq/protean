---
table: fields
order: 330
---
**A dict field cannot be unique**

`domain.init()` raises `IncorrectUsageError`, on every database, for `unique=True` on a field that can hold a dict, and for an `Index` with `unique=True` over one.
In 0.18, `domain.init()` accepted both.
SQLite and the memory database stored a unique `dict[str, int]` field.

---fix---

Hold the keys that must be unique in a [value object with required fields](../../reference/fields/arguments.md#unique), and declare the value object field on the aggregate, entity or projection itself with `unique=True`.
When the keys are not known in advance, remove `unique=True`.
For an existing table or a custom database model, see [Replace a unique dict field in an existing table](#replace-a-unique-dict-field-in-an-existing-table).
