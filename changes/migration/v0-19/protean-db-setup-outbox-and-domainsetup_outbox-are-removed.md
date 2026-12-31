---
table: persistence
order: 50
---
**`protean db setup-outbox` and `Domain.setup_outbox()` are removed**

`protean db setup-outbox` exits with "No such command".
`Domain.setup_outbox()` and `InfrastructureManager.setup_outbox()` raise `AttributeError`.

---fix---

Run [`protean db setup`](../../reference/cli/data/database.md#protean-db-setup) or call `domain.setup_database()`.
On a database under migrations, run `protean db migrate` and `protean db upgrade`.
