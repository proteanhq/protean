---
table: domain-model
order: 350
---
**A `@computed_field` on a domain class raises**

An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a method with Pydantic's `@computed_field` raises `IncorrectUsageError` when Python creates the class.
In 0.18, `to_dict()`, message payloads and stored rows left such a value out.

---fix---

Replace the decorator as [Replace `@computed_field` with `@computed`](#replace-computed_field-with-computed) shows.
See [Pydantic validators and settings](../../reference/domain-elements/object-model.md#pydantic-validators-and-settings).
