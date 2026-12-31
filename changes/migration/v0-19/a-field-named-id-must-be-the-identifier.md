---
table: domain-model
order: 420
---
**A field named `id` must be the identifier**

An aggregate, entity or projection that declares a field named `id` without `identifier=True` raises `IncorrectUsageError` when Protean creates or registers the class, also with `auto_add_id_field=False`.
Commands and events are exempt.
A concrete projection that declares its own identifier and subclasses a base projection with no identifier raises `NotSupportedError`, because the base gets the added `id`.

---fix---

Mark `id` with `identifier=True` when it holds the identity, or rename the field, such as to `legacy_id`.
Declare a base projection with the class keyword, as in `class Base(Projection, abstract=True):`, or declare the identifier on the base.
An abstract projection gets no added `id`.
See [Identity errors](../../reference/domain-elements/identity.md#errors).
