---
table: domain-model
order: 170
---
**`from_value_object()` generates a child's identifier**

`from_value_object()` generates the identifier of a nested child entity when the value object holds `None` for it and the identifier has a default, such as the added `id`. 0.18 raised `ValidationError`.
It also fills the child's `timestamp()` fields that hold `None`, unless the aggregate is event-sourced.

---fix---

Change a test or an `except ValidationError` that expects the error for a child with no identifier.
To refuse such a child, check its identifier before you call `from_value_object()`.
[Building from a value object](../../reference/domain-elements/object-model.md#from_value_object) lists the values it fills.
