---
table: persistence
order: 90
---
**An `update_all` over a changed row raises on the memory adapter**

On the memory adapter, a flush or commit raises `ExpectedVersionError` when another session deleted or changed a row that `update_all()` or `DAO.claim()` wrote inside a Unit of Work.

---fix---

Catch `ExpectedVersionError` for a changed row too.
See [Conflicts at commit](../../reference/adapters/database/memory.md#conflicts-at-commit).
