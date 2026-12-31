---
table: persistence
order: 160
---
**`outside_uow()` returns a new DAO**

`dao.outside_uow()` returns a new DAO and leaves the DAO it is called on unchanged.
Later operations through `repo._dao` join the active Unit of Work.

---fix---

Keep the [returned DAO](../../reference/adapters/database/index.md#outside-the-unit-of-work): `dao = repo._dao.outside_uow()`.
A chained call such as `repo._dao.outside_uow().get(identifier)` needs no change.
