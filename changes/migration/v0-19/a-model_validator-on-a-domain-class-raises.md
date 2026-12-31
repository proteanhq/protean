---
table: domain-model
order: 340
---
**A `@model_validator` on a domain class raises**

An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a Pydantic `@model_validator`, in any mode, raises `IncorrectUsageError` when Python creates the class.

---fix---

On an aggregate, an entity or a value object, state a rule across fields as an [`@invariant`](../domain-behavior/invariants.md).
For any other kind, check the rule in the aggregate or the handler.
Reshape input in a factory method before you construct the object.
See [Pydantic validators and settings](../../reference/domain-elements/object-model.md#pydantic-validators-and-settings).
