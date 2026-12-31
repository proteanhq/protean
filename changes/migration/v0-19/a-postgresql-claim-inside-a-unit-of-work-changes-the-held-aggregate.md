---
table: persistence
order: 180
---
**A PostgreSQL claim inside a Unit of Work changes the held aggregate**

On PostgreSQL, `DAO.claim()` inside a Unit of Work writes the claimed values to the instance the Unit of Work holds and returns it.
In 0.18, `_claim()` returned a new instance.
The claim can [leave out a held aggregate's row](../../reference/adapters/database/postgresql.md#claims-in-a-unit-of-work).

---fix---

Remove code that copies the claimed values to the held instance.
Claim through `repo._dao.outside_uow()` to get new instances in a claim that commits on its own.
