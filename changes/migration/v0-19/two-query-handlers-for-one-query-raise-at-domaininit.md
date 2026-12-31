---
table: domain-model
order: 80
---
**Two query handlers for one query raise at `domain.init()`**

Two query-handler classes that read one query make `domain.init()` raise `IncorrectUsageError`.
`protean check` reports the same error.

---fix---

Keep one handler per query.
Merge the logic into one `@read` method on one handler class, or delete the handler you do not need.
See [`QueryHandler`](../../reference/domain-elements/element-bases.md#query-handler).
