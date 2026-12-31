---
table: persistence
order: 20
---
**SQL Server indexes refuse an unbounded key column**

On SQL Server, an index whose key column maps to a `max`, `TEXT`, `NTEXT`, `IMAGE` or `XML` type raises `IncorrectUsageError` on the first repository access, in `protean db setup`, and in `protean schema render --indexes` for `mssql`.

---fix---

Give the field a `max_length`, or remove the index.
A `max` or `XML` column can move to `include=`.
The [key column rules](../../reference/adapters/database/mssql.md#string-columns-used-as-keys) name the types that `include=` refuses too.
