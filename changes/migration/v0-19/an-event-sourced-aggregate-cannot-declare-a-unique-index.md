---
table: domain-model
order: 70
---
**An event-sourced aggregate cannot declare a unique index**

An `Index(..., unique=True)` on an event-sourced aggregate or one of its entities makes `domain.init()` raise `IncorrectUsageError`.
`protean check` reports the same error.

---fix---

Remove `unique=True` from the index.
A non-unique `Index` still passes.
See [Indexes](../../reference/domain-elements/indexes.md#validation).
