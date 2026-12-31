---
table: persistence
order: 140
---
**`setup_database` creates the tables of an event store that manages its schema**

`domain.setup_database()`, `protean db setup`, `domain.truncate_database()` and `protean db truncate` create the tables of an event store that declares `EventStoreCapabilities.SCHEMA_MANAGEMENT`.
`domain.drop_database()` and `protean db drop` drop them.

---fix---

Remove calls to the event store's `create_schema()` or `drop_schema()` that ran next to these commands.
The memory and Message DB stores need no change.
