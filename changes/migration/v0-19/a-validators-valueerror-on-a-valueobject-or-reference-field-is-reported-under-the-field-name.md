---
table: fields
order: 220
---
**A validator's `ValueError` on a value object field is reported under the field name**

A validator's `ValueError` on a field that holds an object, such as a value object field, is reported under the field name.
Assignment and `_update_data` raise `ValidationError`.

---fix---

Catch `ValidationError` around assignments and `_update_data` calls.
Read `e.messages["<field>"]` in place of `e.messages["_entity"]`.
[`validators`](../../reference/fields/arguments.md#validators) says which fields report every failing validator.
