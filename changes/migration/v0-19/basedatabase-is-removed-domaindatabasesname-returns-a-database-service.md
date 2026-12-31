---
table: persistence
order: 460
---
**`BaseDatabase` is removed, and `domain.databases[name]` returns a `Database` service**

Code that reads an adapter member such as `_engine`, `create_schema()`, `managed` or `owns()` through `domain.databases[name]` fails.
Importing `BaseDatabase` raises `ImportError`.
`domain.init()` raises `ConfigurationError` for an adapter that declares `RAW_QUERIES` or `SCHEMA_MIGRATIONS` and does not subclass the [matching sub-protocol](../../reference/adapters/database/index.md#checking-capabilities-at-runtime).

---fix---

Use the members of the [`Database` service](../../reference/adapters/database/index.md#database-service), such as `get_connection()`, and `get_connection().get_bind()` for the SQLAlchemy engine.
Call `domain.setup_database()` or `domain.drop_database()` in place of `create_schema()` and `drop_schema()`.
Replace `isinstance(domain.databases[name], SADatabase)` with a capability check such as `DatabaseCapabilities.SCHEMA_MIGRATIONS in domain.databases[name].capabilities`.
A custom adapter subclasses `RegisterLookupMixin` and `DatabasePort`, or the sub-protocol for each capability it declares, and sets `name`, `domain` and `config`.
An adapter with schema migrations subclasses `SchemaMigrationDatabasePort`, renames `_schema_migrator()` to `schema_migrator()` and implements the `metadata` property.
Adapter code calls `owns(domain, name, cls)` from `protean.infra.database` in place of `self.owns(cls)`.
