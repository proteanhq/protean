---
table: domain-model
order: 500
---
**`can_transition_to()` raises for an unknown field**

`can_transition_to()` raises `IncorrectUsageError` for a field name the class does not have, such as a misspelled name.

---fix---

Pass the name of a field of the class.
For a child's parent field or a value object field, pass the field's own name, such as `order` or `address`, in place of `order_id` or `address_city`.
See [Programmatic checking](../../reference/fields/simple-fields.md#programmatic-checking).
