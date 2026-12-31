---
table: domain-model
order: 390
---
**`atomic_change` checks the status fields of child entities**

On exit, `atomic_change` raises `ValidationError` for an illegal move of a field with `transitions` on a child entity and restores the aggregate and its children.
`@apply` handlers and aggregate enrichers run inside such a block, so they raise too.

---fix---

Check each child status assignment in `@apply` handlers and aggregate enrichers against the field's `transitions` map.
Run a lone assignment outside a block to get the error at once.
See [Transitions in an `atomic_change` block](../../reference/fields/simple-fields.md#transitions-in-atomic-change).
