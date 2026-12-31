---
table: persistence
order: 480
---
**The table name is set on a database model**

`schema_name=` on an aggregate, entity or projection raises `ConfigurationError` at class creation.
`meta_.schema_name` holds the name derived from the class name.

---fix---

Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves `schema_name=` from the element to a database model.
Read the table name from `domain.repository_for(Order)._dao.schema_name`.
