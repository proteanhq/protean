---
table: persistence
order: 170
---
**A save through `outside_uow()` stays out of the Unit of Work**

Inside a Unit of Work, the commit does not store the events of an aggregate saved through the DAO that `outside_uow()` returns.

---fix---

Save the aggregate with `repo.add()` inside the Unit of Work when it must store the events.
See [Work outside the Unit of Work](../../reference/adapters/database/index.md#outside-the-unit-of-work).
