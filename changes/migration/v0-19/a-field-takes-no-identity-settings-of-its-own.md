---
table: fields
---
**A field takes no identity settings of its own**

`Auto` took `identity_strategy`, `identity_function` and `identity_type`.
`auto()` raises `TypeError` for each of them, and generates its value from the domain's identity settings.

---fix---

Set the strategy, the function and the type [on the domain](../../reference/configuration/index.md#identity_strategy).
For one field that needs another generator, declare the type in the annotation and pass the function as `field(default_factory=...)`.
