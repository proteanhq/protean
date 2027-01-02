---
table: persistence
order: 610
---
**A failed write undoes the changes of its `pre` invariants**

When a write to an aggregate or its child entity fails a check, Protean also [undoes the changes](../../reference/domain-elements/element-bases.md#failed-writes) that an `@invariant.pre` or `@invariant.post` method made for that write.
After a refused assignment to a field that holds no child entities, one kind of change inside the aggregate can stay: an in-place change that a `post` invariant made to another list, dict or set field of the assigned entity.
The change is undone when a `pre` invariant changed the same entity in that write.
Protean discards the events raised on the aggregate during the write, unless a field validator saved the aggregate in that write and the save was not rolled back.

---fix---

Make a change or raise an event that must outlast a failed write in a separate step before that write.
