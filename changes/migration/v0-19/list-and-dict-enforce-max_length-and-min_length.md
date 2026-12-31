---
table: fields
order: 50
---
**`list` and `dict` enforce `max_length` and `min_length`**

A `list` or `dict` field raises `ValidationError` on create and on update for a value outside its `max_length` or `min_length`.
An invalid bound raises `IncorrectUsageError` when Protean creates the class.

---fix---

Raise the bound to the largest count the field must hold, or remove the keyword.
Correct an invalid bound by [the rules for the two keywords](../../reference/fields/arguments.md#max_length-and-min_length).
