---
table: fields
order: 150
---
**Numeric bounds must be finite numbers**

A `min_value`, `max_value`, `greater_than` or `less_than` that is NaN, infinite or [too large](../../reference/fields/simple-fields.md#float) raises `ValidationError` keyed on the bound when Python creates the class.

---fix---

Delete a `min_value` of minus infinity or a `max_value` of plus infinity.
Replace any other non-finite bound with the finite number you meant, or delete it.
