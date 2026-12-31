---
table: domain-model
order: 60
---
**An event-sourced aggregate cannot declare a unique field**

A `unique=True` field on an event-sourced aggregate or one of its entities raises `IncorrectUsageError`, when the aggregate registers or at `domain.init()`.

---fix---

Remove `unique=True` from the field.
The [`unique` reference](../../reference/fields/arguments.md#unique) gives the reason and exempts the identifier.
