---
table: fields
---
**A list or set field cannot be unique**

`domain.init()` raises `IncorrectUsageError`, on every database, for `unique=True` on a list or set field, and for an `Index` with `unique=True` over one or over a nested value object that holds one.
In 0.18, `domain.init()` accepted each of them.

---fix---

When a list has a fixed number of parts, such as a start and an end, hold them in a [value object with required fields](../../reference/fields/arguments.md#unique), and declare the value object field on the aggregate, entity or projection itself with `unique=True`.
To refuse a repeated member, store one record per member with a composite unique index, such as `Index("team_id", "user_id", unique=True)`.
When neither fits, remove `unique=True`.
For an existing table, see [Replace a unique list or set field in an existing table](#replace-a-unique-list-or-set-field-in-an-existing-table).
