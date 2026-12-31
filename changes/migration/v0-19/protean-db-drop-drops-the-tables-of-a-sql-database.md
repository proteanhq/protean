---
table: cli
order: 70
---
**`protean db drop` drops the tables of a SQL database**

`protean db drop` deletes the domain's tables and their rows.
In 0.18 it left every table in place and still reported success.
`domain.drop_database()` left them too when nothing had used them earlier in the process.

---fix---

Remove `protean db drop` from a script that has to keep its data.
`protean db setup` alone creates the missing tables.
See [what the command drops](../../reference/cli/data/database.md#protean-db-drop).
