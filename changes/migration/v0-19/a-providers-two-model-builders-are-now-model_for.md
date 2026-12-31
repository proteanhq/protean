---
table: adapter-authors
order: 150
---
**A provider's two model builders are now `model_for()`**

Protean no longer calls `construct_database_model_class()` or `decorate_database_model_class()`.
A custom database adapter without `model_for()` raises `ConfigurationError` that names `model_for` when the domain loads it.

---fix---

Replace the two methods with `model_for(entity_cls, model_cls=None)`.
Build a model when `model_cls` is `None`, and decorate `model_cls` when it is given.
