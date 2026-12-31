---
table: persistence
order: 490
---
**Raw SQL indexes are declared on a database model**

An `Index.from_sql(...)` entry in the `indexes` of an aggregate, entity or projection raises `IncorrectUsageError` at registration.
A portable `Index(...)` on a database model raises the same error.

---fix---

Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves each `Index.from_sql(...)` entry to the `indexes` of the element's database model.
Keep portable `Index(...)` entries on the element.
