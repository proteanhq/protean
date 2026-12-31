---
table: fields
order: 70
---
**`_create_new()` refuses Pydantic hooks on the identifier**

`_create_new()` raises `IncorrectUsageError` on an aggregate with a Pydantic `@field_validator` or `@validator` on the identifier or `"*"`, or with a `model_config` that differs from the one Protean sets.
In 0.18, it skipped both.

---fix---

Remove the setting and every such validator, [inherited ones too](../../reference/domain-elements/identity.md#errors).
Check the identity with `field(validators=[...])`, or with `auto(identifier=True, validators=[...])` if Protean generates it.
Normalize it in the factory method before you pass it to `_create_new()`.
