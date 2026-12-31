---
table: fields
order: 240
---
**A child entity field raises `ValidationError` for text or a number**

Assigning or passing text or a number to a child entity field, as in `Department(dean="x")` or `University(departments=["x"])`, raises `ValidationError` keyed `_entity`.
In 0.18 it raised `AttributeError`.

---fix---

Catch `ValidationError` in place of `AttributeError`.
See [Children given as dicts](../../reference/fields/association-fields.md#children-given-as-dicts).
