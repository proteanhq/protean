---
table: persistence
order: 70
---
**A save inside `atomic_change` raises**

`repository.add()`, `DAO.save()`, `DAO.save_if_absent()`, `DAO.update()` and `UnitOfWork.commit()` raise `IncorrectUsageError` for an aggregate with an open `atomic_change` block, and for its child entities.
They also raise inside an `@invariant.pre` or `@invariant.post` method that [a field assignment or a change to a child list](../../reference/guarantees.md#no-save-inside-an-open-change) runs.
The same calls raise inside a `post` invariant that runs when the block ends, or when `raise_()` ends on an event-sourced aggregate.
For the first event, `raise_()` also runs these invariants on a copy of the aggregate, and this check does not cover a save of that copy.
Such a save can store an event that the invariant raised on the copy, even when the invariant then refuses the change.
A call that raises writes no row or event.

---fix---

Move the save or the commit after the `atomic_change` block, and out of the invariant into the code that changes the aggregate.
Check aggregate enrichers and `@apply` handlers that save the aggregate, because Protean runs both inside a block.
