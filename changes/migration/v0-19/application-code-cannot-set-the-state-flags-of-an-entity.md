---
table: domain-model
---
**Application code cannot set the state flags of an entity**

Calling `mark_new`, `mark_saved`, `mark_changed` or `mark_destroyed` on the `state_` of an entity or a projection raises `AttributeError`.

---fix---

Delete the call in application code.
A new entity is already new, and assigning a field marks a stored entity changed.
Save a state-stored aggregate or a database-backed projection through its repository to mark it saved, in a test too.
Call `items.remove(item)` and save the aggregate to delete a child.
An event-sourced aggregate, its entities and a cache-backed projection stay new after a save.
In a database adapter, call `mark_retrieved()` on each entity the adapter loads itself.
See [Entity state tracking](../../concepts/internals/query-system.md#entity-state-tracking).
