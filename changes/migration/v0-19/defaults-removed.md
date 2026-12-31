---
table: domain-model
order: 510
---
**`defaults()` removed**

Protean no longer calls a `defaults()` method on an aggregate, entity, value object or projection, so the field it filled keeps its declared default, usually `None`.
A `super().defaults()` call raises `AttributeError`.

---fix---

Move the computation into a factory classmethod named after the domain action, such as `Invoice.issue()`, that returns `cls(...)`.
Test the optional argument with `is None`.
