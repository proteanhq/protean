---
table: persistence
order: 70
---
**A save inside `atomic_change` raises**

`repository.add()`, `DAO.save()`, `DAO.save_if_absent()`, `DAO.update()` and `UnitOfWork.commit()` raise `IncorrectUsageError` for an aggregate with an open `atomic_change` block, and for its child entities.
They also raise inside an `@invariant.pre` or `@invariant.post` method that [a field assignment or a change to a child list](../../reference/guarantees.md#no-save-inside-an-open-change) runs.
No row or event is written.

---fix---

Move the save or the commit after the `atomic_change` block, and out of the invariant into the code that changes the aggregate.
Check aggregate enrichers and `@apply` handlers that save the aggregate, because Protean runs both inside a block.
