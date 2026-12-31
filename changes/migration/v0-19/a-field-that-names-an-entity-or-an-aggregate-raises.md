---
table: fields
order: 140
---
**A field that names an entity or an aggregate raises**

A field that names an aggregate raises `IncorrectUsageError` on every element.
A field that names an entity raises it on a process manager, command, event, value object, projection or query.
The check also reads the value of a `type` statement, such as `type Buyers = list["Customer"]`.
A quoted name can raise later, at `domain.init()`.

---fix---

Hold the aggregate's identifier, such as `customer_id: str`, or declare a value object with the fields the element needs.
[Legal field types](../../reference/fields/defining-fields.md#legal-field-types) says which one fits each element.
Update a test that matches the old message text, such as "can only contain basic field types" or "Value Objects cannot have associations".
