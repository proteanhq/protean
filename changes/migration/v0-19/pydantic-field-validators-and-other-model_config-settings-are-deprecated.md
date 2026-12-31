---
table: domain-model
order: 370
---
**Pydantic field validators and other `model_config` settings are deprecated**

A domain class that declares a Pydantic `@field_validator` or `@validator`, or sets any other `model_config` value that differs from Protean's, emits `RemovedInProtean021Warning` when Python creates it.
The warning names the class, each validator and each setting.
They work until 0.21.0, when such a class raises.
`_create_new()` [refuses some of them](#_create_new-refuses-pydantic-hooks-on-the-identifier) from 0.19.0.

---fix---

Check one value with [`field(validators=[...])`](../../reference/fields/arguments.md#validators).
State a rule across fields as an `@invariant` on an aggregate, an entity or a value object.
Normalize a value, such as to lower case, in a factory method before you construct the object.
[Pydantic validators and settings](../../reference/domain-elements/object-model.md#pydantic-validators-and-settings) states when an inherited validator or setting warns.
