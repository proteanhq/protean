---
table: domain-model
order: 50
---
**A cache-backed projection rejects a database model**

A database model for a cache-backed projection raises `IncorrectUsageError`.
Registration raises when the model names the projection as a class and the projection already has its cache.
`domain.init()` raises in every other case.

---fix---

Delete the model.
To keep its table name or columns, store the projection in a database instead of a cache.
See [`Projection`](../../reference/domain-elements/element-bases.md#projection).
