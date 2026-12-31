---
table: domain-model
order: 130
---
**An annotation that names an undefined class raises at `domain.init()`**

`domain.init()` raises `ConfigurationError` when a quoted field annotation on an aggregate, entity, event, command, query, projection or process manager names a class that does not exist.

---fix---

Correct the name, or define the value object it names in the element's module or register it with the domain.
See [Deferred annotations](../../reference/fields/defining-fields.md#deferred-annotations).
