---
table: server
order: 10
---
**The server stops when an outbox table is missing**

With the outbox on, the server stops at startup with `ConfigurationError` when a managed database provider has no outbox table.

---fix---

Run `protean db setup` before you start the server.
On a database under migrations, run `protean db migrate` and `protean db upgrade`.
The [`outbox` reference](../../reference/configuration/index.md#outbox) lists the providers that need the table.
