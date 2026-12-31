---
table: domain-model
order: 360
---
**A `model_config` that weakens Protean's checks raises**

A domain class raises `IncorrectUsageError` when Python creates it, if its own or an inherited `model_config` changes `extra`, `validate_default` or, on an aggregate, entity, projection or process manager, `validate_assignment`.
In 0.18, `extra="allow"` kept undeclared fields on the object.

---fix---

Remove the setting.
Declare a field for each value the class holds, or hold free-form data in a `dict[str, Any]` field.
If the class set `validate_default=False`, correct each `default_factory` that returns a value its field refuses.
If it set `validate_assignment=False`, correct each assignment that now raises `ValidationError`.
Then [correct the stored data](#correct-the-stored-data), because a load refuses a stored value that breaks a field check.
[Pydantic validators and settings](../../reference/domain-elements/object-model.md#pydantic-validators-and-settings) lists the refused values.
