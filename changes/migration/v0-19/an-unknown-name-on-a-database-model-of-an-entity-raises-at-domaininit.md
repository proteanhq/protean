---
table: persistence
order: 730
---
**An unknown name on a database model of an entity raises at `domain.init()`**

A database model of an entity that declares a name the entity does not have [can pass registration](../../reference/domain-elements/element-bases.md#unknown-names).
The next `domain.init()` or `domain.check()` then raises `IncorrectUsageError`.
In 0.18, a model whose `part_of` is a class raised it at registration.

---fix---

Correct the name, or remove the attribute.
In a test that expects the error from `domain.register()`, call `domain.init()` inside the `pytest.raises` block.
