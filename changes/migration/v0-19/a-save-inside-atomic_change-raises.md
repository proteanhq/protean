---
table: persistence
order: 70
---
**A save inside `atomic_change` raises**

`repository.add()`, `DAO.save()`, `DAO.save_if_absent()`, `DAO.update()` and `UnitOfWork.commit()` raise `IncorrectUsageError` for an aggregate with an open `atomic_change` block, and for its child entities.
They also raise inside a `post` invariant that runs when the block ends, or when `raise_()` ends on an event-sourced aggregate.
For the first event, `raise_()` runs these invariants first on a copy that holds no events, and a save of that copy does not raise.
That save stores only the events that the invariant raised on the copy.
The same calls raise inside [some other invariants](../../reference/guarantees.md#no-save-inside-an-open-change) that a change to the aggregate runs.
A call that raises writes no row or event.

---fix---

Move the save or the commit after the `atomic_change` block, and out of the invariant into the code that changes the aggregate.
Check aggregate enrichers and `@apply` handlers that save the aggregate, because Protean runs both inside a block.
