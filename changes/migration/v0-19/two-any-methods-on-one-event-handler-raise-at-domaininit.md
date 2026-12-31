---
table: domain-model
order: 530
---
**Two `$any` methods on one event handler raise at `domain.init()`**

An event handler with more than one `@handle("$any")` method, inherited methods included, raises `IncorrectUsageError` at `domain.init()`.

---fix---

Merge the logic into one `@handle("$any")` method.
See [`EventHandler`](../../reference/domain-elements/element-bases.md#event-handler).
