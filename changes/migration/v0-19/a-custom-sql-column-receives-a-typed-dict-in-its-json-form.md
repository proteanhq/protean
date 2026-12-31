---
table: persistence
order: 670
---
**A custom SQL column receives a typed dict in its JSON form**

A custom column type, such as a `TypeDecorator`, on a `dict[str, T]` field receives times, dates, `Decimal`, `bytes`, `uuid.UUID` and Enum values in their JSON form.
One that calls a method of the Python value, such as `isoformat()`, fails on save, in `update_all()` and in `claim()`.
The last two also pass a list in its JSON form.

---fix---

Remove the custom column type, or make it take the [JSON forms](../../reference/fields/simple-fields.md#json-forms).
