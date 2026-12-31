---
table: persistence
order: 610
---
**A failed write undoes the changes of its `pre` invariants**

When a write to an aggregate or its child entity fails a check, Protean also [undoes the changes](../../reference/domain-elements/element-bases.md#failed-writes) that an `@invariant.pre` method made for that write.
For a failed change to a child list, it undoes the changes of an `@invariant.post` method too.
It discards the events raised on the aggregate during the write, unless a `post` invariant saved the aggregate in that write and the save was not rolled back before the write failed.

---fix---

Make a change or raise an event that must outlast a failed write in a separate step before that write.
