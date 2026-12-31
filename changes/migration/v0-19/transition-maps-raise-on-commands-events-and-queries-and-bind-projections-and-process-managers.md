---
table: fields
order: 190
---
**Transition maps raise on commands, events and queries, and bind projections and process managers**

A `transitions` map on a command, event or query, or `transitions={}` on a value object, raises `IncorrectUsageError` when Python creates the class.
A projection or process manager refuses a move outside its map with `ValidationError`.
`transitions={}` makes every state terminal.

---fix---

Drop the map on a command, event, query or value object.
On a projection or process manager, add each missing move to the map.
Remove `transitions={}` where every change was meant to pass.
See [Enum fields and `transitions`](../../reference/fields/simple-fields.md#status).
