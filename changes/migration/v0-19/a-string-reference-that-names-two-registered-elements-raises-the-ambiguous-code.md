---
table: domain-model
order: 120
---
**A string reference that names two registered elements raises the ambiguous code**

A string reference such as `part_of="Order"` that matches two registered elements of one kind, such as two aggregates, makes `domain.init()` raise `ConfigurationError` with code `CONFIG_AMBIGUOUS_ELEMENT_NAME`.
An entity's `part_of` and a `HasMany`, `HasOne` or `Reference` field raise it also when one element is an aggregate and the other is an entity.
`protean check` reports the same error.

---fix---

Name the class by its fully qualified name, as in `part_of="shop.billing.Order"`, or rename one class.
Check `exc.code` where code matched the `Unresolved references` text.
See [`CONFIG_AMBIGUOUS_ELEMENT_NAME`](../../reference/init-diagnostics.md#config-ambiguous-element-name).
