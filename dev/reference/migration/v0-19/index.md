# Migrating to 0.19

From 0.18 to 0.19

Protean 0.19 needs Python 3.12, changes the column types of several fields, and raises on declarations that 0.18 accepted. Work through the checklist to upgrade. Then look up each error you meet in the change tables.

## Upgrade checklist

1. **Run Python 3.12 or newer.** Protean 0.19 uses the type parameter syntax of PEP 695, which Python 3.11 cannot parse. On Python 3.11, pip and uv install the newest 0.18 release. A uv project that declares `requires-python = ">=3.11"` stays on 0.18 on any interpreter, with no error.

   1. Install Python 3.12 or newer, and recreate the virtual environment with it.
   1. Set `requires-python = ">=3.12"` in your project's `pyproject.toml`.
   1. Move each CI job and Docker base image to 3.12 or newer, such as `python:3.12-slim`.

1. **Require Alembic 1.18 or newer.** The `postgresql`, `postgresql-psycopg2`, `sqlite`, `mssql` and `mysql` extras require `alembic>=1.18.0`. Alembic 1.13.0 to 1.17.2 report the SQL event store's `messages.global_position` column as changed on SQLite, so `protean db check` reports drift. A project that pins or locks Alembic below 1.18.0 fails to resolve. Set the requirement to `>=1.18.0` or remove the pin, then update the lock file, such as with `uv lock --upgrade-package alembic`.

1. **Install Protean 0.19.**

1. **Run `protean upgrade` on your source.** `protean upgrade <path>` rewrites the 0.18 forms, such as field functions, and prints a finding for each rewrite to review. The [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md) lists the rewrites. Then run `protean upgrade --check <path> --domain <module>` for the readiness checks. The command moves [stored names, table names and SQL indexes](#stored-names-table-names-and-sql-indexes-move-to-a-database-model) to database models. It reports the first three of these database changes, the first one only for a class that lists `BaseProvider` as a base. It rewrites none of them, so fix each one by hand:

   - [A database class names its model class](#a-database-class-names-its-model-class)
   - [A rename on a database model needs `database_type`](#a-rename-on-a-database-model-needs-database_type)
   - [A string attribute on a memory or Elasticsearch model renames its field](#a-string-attribute-on-a-memory-or-elasticsearch-model-renames-its-field)
   - [A string attribute on a SQLAlchemy model is refused](#a-string-attribute-on-a-sqlalchemy-model-is-refused)
   - [An unknown name on a database model of an entity raises at `domain.init()`](#an-unknown-name-on-a-database-model-of-an-entity-raises-at-domaininit)
   - [A renamed SQL column takes NOT NULL and UNIQUE from its field](#a-renamed-sql-column-takes-not-null-and-unique-from-its-field)

1. **Regenerate `.protean/ir.json`.** Several changes alter the IR, and `protean ir check` reports a committed baseline as stale:

   ```
   protean ir show --domain <module> --canonical > .protean/ir.json
   ```

1. **Migrate the database and stored data.** Each of these changes has steps for existing tables, indexes, streams or stored messages in some deployments. Run the steps of each one that applies before you deploy:

   - [Outbox claim order](#outbox-claim-order)
   - [Outbox rows wait for their partition key's earlier rows](#outbox-rows-wait-for-their-partition-keys-earlier-rows)
   - [Event-sourced commits on an own-connection event store](#event-sourced-commits-on-an-own-connection-event-store)
   - [The processed-message marker stores unsent messages](#the-processed-message-marker-stores-unsent-messages)
   - [The outbox and the processed-message marker store a text `id`](#the-outbox-and-the-processed-message-marker-store-a-text-id)
   - [SQL Server stores `DateTime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2)
   - [Elasticsearch maps long string fields to `text`](#elasticsearch-maps-long-string-fields-to-text)
   - [Elasticsearch maps a field with `choices` by its values' type](#elasticsearch-maps-a-field-with-choices-by-its-values-type)
   - [Elasticsearch stores a `Decimal` as exact text](#elasticsearch-stores-a-decimal-as-exact-text)
   - [A database model's `schema_name` names its table](#a-database-models-schema_name-names-its-table)
   - [A declared identifier gets a column of its own type](#a-declared-identifier-gets-a-column-of-its-own-type)
   - [`Auto(increment=True)` is removed](#autoincrementtrue-is-removed)
   - [Replace `@computed_field` with `@computed`](#replace-computed_field-with-computed)
   - [A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length)
   - [A `Decimal` field declares `precision` and `scale` together](#a-decimal-field-declares-precision-and-scale-together)
   - [SQLite stores a `Decimal` as exact text](#sqlite-stores-a-decimal-as-exact-text)
   - [A free-form list is a `JSON` column on PostgreSQL](#a-free-form-list-is-a-json-column-on-postgresql)
   - [Enum and UUID fields store their values in typed columns](#enum-and-uuid-fields-store-their-values-in-typed-columns)
   - [Time, timedelta and set fields get columns of their own type](#time-timedelta-and-set-fields-get-columns-of-their-own-type)
   - [`bytes` fields get a binary column](#bytes-fields-get-a-binary-column)
   - [`contains` on a list field takes a list](#contains-on-a-list-field-takes-a-list)
   - [`exact` and `in` on a list or set field compare the whole collection](#exact-and-in-on-a-list-or-set-field-compare-the-whole-collection)
   - [Optional value objects get nullable columns](#optional-value-objects-get-nullable-columns)
   - [A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object)
   - [Replace a unique dict field in an existing table](#replace-a-unique-dict-field-in-an-existing-table)
   - [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint)
   - [A field named `element_type` raises](#a-field-named-element_type-raises)
   - [A constructor refuses a dict where an object is expected](#a-constructor-refuses-a-dict-where-an-object-is-expected)
   - [`Custom` becomes `field(converter=..., serializer=...)`](#custom-becomes-fieldconverter-serializer)
   - [Queries and indexes take domain names](#queries-and-indexes-take-domain-names)
   - [Identifier columns are NOT NULL, and indexes on optional fields gain a sort index](#identifier-columns-are-not-null-and-indexes-on-optional-fields-gain-a-sort-index)
   - [Two events or commands with one class name raise at `domain.init()`](#two-events-or-commands-with-one-class-name-raise-at-domaininit)
   - [A `uuid` identity is a `UUID` object](#a-uuid-identity-is-a-uuid-object)
   - [A child with a `Reference` to another class gains a parent link](#a-child-with-a-reference-to-another-class-gains-a-parent-link)
   - [`Float` and `Integer` fields reject a boolean](#float-and-integer-fields-reject-a-boolean)
   - [`DateTime` fields hold UTC-aware values](#datetime-fields-hold-utc-aware-values)
   - [`time` fields refuse a UTC offset](#time-fields-refuse-a-utc-offset)
   - [A `str` or collection field refuses an empty value](#a-str-or-collection-field-refuses-an-empty-value)
   - [Event handler and projector categories get the domain prefix](#event-handler-and-projector-categories-get-the-domain-prefix)
   - [Elasticsearch prefixes a database model's `schema_name`](#elasticsearch-prefixes-a-database-models-schema_name)
   - [A Unit of Work refuses the work of another domain](#a-unit-of-work-refuses-the-work-of-another-domain)
   - [A load checks every stored value](#a-load-checks-every-stored-value)
   - [A child with `via` stores one link to its parent](#a-child-with-via-stores-one-link-to-its-parent)
   - [An event-sourced rebuild checks the state after the last event](#an-event-sourced-rebuild-checks-the-state-after-the-last-event)

1. **Check the change tables.** Each row under [Changes](#changes) names what changed, the error or symptom you see, and the fix.

## Changes

### Persistence

| What changed                                                                             | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ---------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **A Unit of Work commits only under the domain it started in**                           | `commit()` and `rollback()` of a Unit of Work raise `TransactionError` while another domain's context is active. A `with UnitOfWork():` block raises the same error when it ends inside another domain's context.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Commit or roll back under the domain context the Unit of Work started in. Run the other domain's work after the Unit of Work ends.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **SQL Server indexes refuse an unbounded key column**                                    | On SQL Server, an index whose key column maps to a `max`, `TEXT`, `NTEXT`, `IMAGE` or `XML` type raises `IncorrectUsageError` on the first repository access, in `protean db setup`, and in `protean schema render --indexes` for `mssql`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Give the field a `max_length`, or remove the index. A column that maps to `max` or `XML` may move to `include=`. A `TEXT`, `NTEXT` or `IMAGE` column may not.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Elasticsearch schema commands cover the outbox and skip abstract elements**            | The Elasticsearch provider's `drop_schema()` and `clear()` delete and empty the outbox and `processed_message` indexes. `create_schema()`, `clear()` and `drop_schema()` skip abstract aggregates, entities and projections.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Delete by hand any index an earlier `create_schema()` made for an abstract element. Check tests that call `clear()` or `drop_schema()` with the outbox on.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`protean db setup-outbox` and `Domain.setup_outbox()` are removed**                    | `protean db setup-outbox` exits with "No such command". `Domain.setup_outbox()` and `InfrastructureManager.setup_outbox()` raise `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Run [`protean db setup`](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-setup) or call `domain.setup_database()`. On a database under migrations, run `protean db migrate` and `protean db upgrade`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A standard repository on an event-sourced aggregate raises**                           | Registering a standard repository for an event-sourced aggregate raises `IncorrectUsageError` with code `USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE`. It raises at registration when the aggregate is already event sourced, and at `domain.init()` otherwise.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Declare the repository as a subclass of `EventSourcedRepository` with the aggregate as `part_of`. `domain.repository_for()` then returns an instance of it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A save inside `atomic_change` raises**                                                 | `repository.add()`, `DAO.save()`, `DAO.save_if_absent()` and `DAO.update()` raise `IncorrectUsageError` when the aggregate has an `atomic_change` block open, for the aggregate and for any of its child entities. `UnitOfWork.commit()` raises it for a saved aggregate with a block open, and the Unit of Work stays in progress. No row or event is written. A save of the aggregate raises the same error inside an `@invariant.pre` method that a field assignment, a list call on a `HasMany` field, `add_<field>()` or `remove_<field>()` runs. It also raises inside an `@invariant.post` method that `add_<field>()`, `remove_<field>()` or an assignment to a `HasOne` field runs. `UnitOfWork.commit()` raises it inside the same methods for a saved aggregate.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Move the save or the commit after the `atomic_change` block exits, and out of the invariant into the code that changes the aggregate. Check aggregate enrichers and `@apply` handlers that save the aggregate, because Protean runs both inside a block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **A lost `save_if_absent` key with events raises on the memory adapter**                 | On the memory adapter, a `save_if_absent()` inside a Unit of Work whose unique key another session took raises `ExpectedVersionError` at the next flush when the aggregate holds events. The Unit of Work rolls back and appends no events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Catch `ExpectedVersionError` for a lost unique key too, and stop looking for such a row in `dropped_rows`. A `@handle` method re-runs under `server.version_retry`, and its `save_if_absent()` then returns `None`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **An `update_all` over a changed row raises on the memory adapter**                      | On the memory adapter, a flush or commit raises `ExpectedVersionError` when another session deleted or changed a row that `update_all()` wrote inside a Unit of Work. `DAO.claim()` writes through `update_all()` and raises the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Catch `ExpectedVersionError` for a changed row too. A `@handle` method that opens its own Unit of Work re-runs under `server.version_retry` and reads the other session's change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`QuerySet.raw()` binds `data` on SQLAlchemy and rejects it on the memory adapter**     | The SQLAlchemy adapter binds the `data` of `QuerySet.raw(query, data)` to the query's named placeholders. The memory adapter raises `NotSupportedError` for non-empty `data`. Both raise `IncorrectUsageError` when `data` is neither `None` nor a mapping.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Pass `data` as a dict that maps placeholder names to values, or drop the argument. On the memory adapter, drop a non-empty `data`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A chained query call keeps the limit as it was set**                                   | `filter()`, `exclude()`, `order_by()`, `offset()` and `only()` keep a `None` or 0 limit. `limit(None).filter(...)` returns every match, at most 10000 on Elasticsearch, and `delete()` on that query removes every match.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Call `limit()` with a number where code relied on the default limit after `limit(None)`. Call `limit(None)` to fetch every record where code chained a call after `limit(0)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A unique field with `referenced_as` rejects a duplicate**                              | Adding a second aggregate with a taken value in a `unique=True` field that sets `referenced_as` raises `ValidationError` keyed on the field name, on every provider. The deprecated `DAO.update()` raises it too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Catch `ValidationError` in place of `TransactionError` to detect such a duplicate. Expect `ValidationError` on the second save in tests on the memory and Elasticsearch providers.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Deleting an absent cache or database raises `KeyError`**                               | `del domain.caches[name]` or `del domain.databases[name]` for a name that is not configured raises `KeyError` naming the key.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Use `pop()` with a default, as in `domain.caches.pop("reporting", None)` or `domain.databases.pop("analytics", None)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **`setup_database` creates the tables of an event store that manages its schema**        | `domain.setup_database()`, `protean db setup`, `domain.truncate_database()` and `protean db truncate` create the tables of an event store that declares `EventStoreCapabilities.SCHEMA_MANAGEMENT`. `domain.drop_database()` and `protean db drop` drop them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Remove calls to the event store's `create_schema()` or `drop_schema()` that ran next to these commands. The memory and Message DB stores need no change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Provider capability helpers removed**                                                  | `has_capability`, `has_all_capabilities` and `has_any_capability` are gone from providers, and Protean calls no override of them. A built-in provider's `capabilities` holds extra flags, so `==` against a convenience set such as `DatabaseCapabilities.IN_MEMORY` is false.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Test flags with `in` for all of a set and `&` for any of a set, as in `DatabaseCapabilities.RAW_QUERIES in provider.capabilities`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **`outside_uow()` returns a new DAO**                                                    | `dao.outside_uow()` returns a new DAO and leaves the DAO it is called on unchanged. Later operations through `repo._dao` join the active Unit of Work.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Keep the returned DAO: `dao = repo._dao.outside_uow()`. A chained call such as `repo._dao.outside_uow().get(identifier)` needs no change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **A save through `outside_uow()` stays out of the Unit of Work**                         | Inside a Unit of Work, a save through the DAO that `outside_uow()` returns writes the row in its own session. The Unit of Work keeps its tracked instance, and the commit does not store the saved aggregate's events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Save the aggregate with `repo.add()` inside the Unit of Work when the Unit of Work must store its events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **A provider's `is_alive()` is now `ping()`**                                            | Calling `is_alive()` on a provider raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Call `ping()`, as in `domain.databases["default"].ping()`. A custom provider renames its method. `is_alive()` on a process or a thread is unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A provider's `_data_reset()` is now `clear()`**                                        | Calling `_data_reset()` on a provider raises `AttributeError`. `DomainFixture` and the `test_domain` fixture call the new name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Call `clear()` on each database in `domain.databases.values()`. A custom provider renames its method.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A provider's `_create_database_artifacts()` is now `create_schema()`**                 | Calling `_create_database_artifacts()` on a provider raises `AttributeError`. `domain.setup_database()` calls `create_schema()` and skips an override under the old name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Rename a custom provider's override to `create_schema()`. Call `domain.setup_database()` in place of the method on a provider.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A provider's `_drop_database_artifacts()` is now `drop_schema()`**                     | Calling `_drop_database_artifacts()` on a provider raises `AttributeError`. `domain.drop_database()` calls `drop_schema()` and skips an override under the old name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Rename a custom provider's override to `drop_schema()`. Call `domain.drop_database()` in place of the method on a provider.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A provider's `get_dao()` is now `dao_for()`**                                          | Calling `get_dao()` on a provider raises `AttributeError`. The repository calls `dao_for(entity_cls, model_cls)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Rename a custom provider's `get_dao` to `dao_for` and its second argument to `model_cls`. Call `dao_for()` where code called `get_dao()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **A provider's `pool_stats()` is now `health().pool`**                                   | Calling `pool_stats()` on a database raises `AttributeError`. A custom database adapter must implement `health()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Read `domain.databases[name].health().pool`. It holds `size`, `checked_out`, `overflow` and `checked_in`, and is `None` for a database without a pool. A custom adapter implements `health()` and returns a `DatabaseHealth`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A provider's `conn_info` is now `config`**                                             | Reading `conn_info` on a database raises `AttributeError`. On Elasticsearch, `database_uri` in `domain.config` keeps the JSON string you configured after `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Read `domain.databases[name].config`. Parse an Elasticsearch `database_uri` string with `json.loads()` before you read `hosts`. A custom provider takes `(name, domain, config)` and keeps the table as `config`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Event store `_write` is now `write_message`**                                          | Calling `_write` on an event store adapter raises `AttributeError`. With a SQL event store that shares the `default` database, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Call `write_message` with the same arguments, and rename the method in a custom event store. Handle a `None` return from `write_message`, `append` or `domain.process()` inside a Unit of Work.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Reading one stream uses `get_stream_messages`**                                        | Calling `_read` on an event store adapter raises `AttributeError`. A custom event store must implement `get_stream_messages`, `get_category_messages` and `get_all_messages`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Replace `_read("user-1", ...)` with `get_stream_messages(stream_name, position=0, limit=1000)`. The read includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Reading a category uses `get_category_messages`**                                      | A read of category `user` on the memory store no longer returns the rows of `poweruser-1`. The memory store raises `NotSupportedError` when `consumer_group_member` or `consumer_group_size` is given.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Replace `_read("user", ...)` with `get_category_messages(category, position=0, limit=1000)`. The read pages by `global_position` and includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Reading the whole store uses `get_all_messages`**                                      | Calling `_read("$all")` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Call `get_all_messages(position=0, limit=1000)`. It takes no stream name, pages by `global_position` and includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **The last message has one method per scope**                                            | Calling `_read_last_message(stream_name)` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Call `get_last_stream_message("user-1")` for a stream, `get_last_category_message("user")` for a category, or `get_last_message()` for `$all`. Each returns the raw row with the highest position, or `None`. A custom event store implements all three.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Event store `_stream_identifiers` is now `stream_ids`**                                | Calling `_stream_identifiers(category)` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Call `stream_ids(category)` on the adapter, and rename the method in a custom event store. It returns the ID part of each stream in the category.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Event store `_data_reset` is now `clear`**                                             | A test fixture that calls `_data_reset()` on the event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Call `domain.event_store.clear()`. `DomainFixture` already calls it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **`MessageDBStore.client` is now `get_connection()`**                                    | Reading `client` on the Message DB store raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Call `domain.event_store.get_connection()`. It returns the same `MessageDB` client and opens the connection pool on first use.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`EventStore.read` takes `limit` and no longer takes `sql`**                            | `domain.event_store.read()` raises `TypeError` on the old row-count keyword. A positional call such as `read("user-1", None, 5)` now passes `None` as `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Pass `position` and `limit` by keyword: `domain.event_store.read("user-1", position=5, limit=20)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **`stream_head_position` is now `category_head_position`**                               | Calling `stream_head_position` on the event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Call `domain.event_store.category_head_position(category)`. It returns `-1` for an empty category, and accepts `$all` and a stream name such as `user-1`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`EventStore` moved to `protean.infra`**                                                | Importing `EventStore` from `protean.adapters.event_store` fails. `domain.event_store` has no `store` property. `BaseEventStore._last_event_of_type` and `BaseEventStore._events_of_type` are removed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Import `EventStore` from `protean.infra`. Call each method you called on `domain.event_store.store` on `domain.event_store` itself, and call `clear()` in place of `_data_reset()`. The [call table](#event-store-calls-before-and-after) maps each call. To find the events of one type, call `domain.event_store.read_all(stream)` and filter on `message.metadata.headers.type`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A memory event store row carries `time` as a `datetime`**                              | A raw row from the memory event store carries `time` as a `datetime`, as on Message DB. `datetime.fromisoformat(row["time"])` raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Use `row["time"]` directly.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A memory event store write survives a Unit of Work rollback**                          | On the memory event store, a message appended inside a Unit of Work that then raises stays in the store. A test that counts events or commands after a rollback counts them too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Change the expected count to the one Message DB gives. Read rows through `domain.event_store._adapter` with `get_stream_messages`, `get_category_messages` or `get_all_messages`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Import `CausationNode` from `protean.infra`**                                          | Importing `CausationNode` from `protean.port.event_store` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Import `CausationNode` from `protean.infra`. Its fields do not change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Import `IntegrityReport` and `IntegrityViolation` from `protean.infra`**               | Importing `IntegrityReport` or `IntegrityViolation` from `protean.port.event_store` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Import both from `protean.infra`. Call `domain.event_store.verify()` to run the check.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Causation tracing and `verify()` are no longer adapter methods**                       | Calling `trace_causation`, `trace_effects`, `build_causation_tree` or `verify` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Call the method on `domain.event_store`. For another adapter, call `integrity.verify(adapter)` or `causation.build_causation_tree(adapter, correlation_id)` from `protean.infra`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **The `VERIFY_*` constants are now `ViolationKind`**                                     | The six `VERIFY_*` constants on the event store adapter class are gone. `IntegrityViolation.kind` is a `ViolationKind` member, which equals the old string.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Compare `violation.kind` with a `ViolationKind` member from `protean.infra`, such as `ViolationKind.POSITION_GAP`. A comparison with a plain string such as `"position_gap"` keeps working.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **`verify()` leaves snapshots out of its counts**                                        | On the memory and Message DB event stores, `message_count` and `stream_count` leave out snapshot streams, as on the `sql` store. Both numbers drop on a memory or Message DB store that holds snapshots, in `IntegrityReport` and in the output of `protean eventstore verify`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Lower the expected counts in a test or script that compares them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`build_causation_tree` writes `time` in ISO 8601**                                     | When a row's `time` is a `datetime`, `CausationNode.time` reads `2026-04-01T12:00:00+00:00` in place of `2026-04-01 12:00:00+00:00`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Update code that compares `time` with a hard-coded string. `datetime.fromisoformat()` reads both forms.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **The database port is named Database**                                                  | An old import path such as `protean.port.provider` raises `ImportError`. A renamed option such as `provider=` raises `ConfigurationError` that names its replacement. `domain.providers` and `meta_.provider` raise `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Rename `provider=` to `database=` on aggregates, projections and subscribers, `database=` to `database_type=` on repositories and database models, and imports and classes by the [rename table](#database-names-before-and-after).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`BaseDatabase` is removed, and `domain.databases[name]` returns a `Database` service** | `domain.databases[name]` returns a `Database` service, so code that reads an adapter member such as `_engine`, `create_schema()`, `managed` or `owns()` through it fails. Importing `BaseDatabase` raises `ImportError`. `domain.init()` raises `ConfigurationError` for an adapter that declares `RAW_QUERIES` or `SCHEMA_MIGRATIONS` and does not subclass the matching sub-protocol.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Call `get_connection()` for the native handle, and `get_connection().get_bind()` for the SQLAlchemy engine behind a session. Call `domain.setup_database()` or `domain.drop_database()` in place of `create_schema()` and `drop_schema()`. Replace `isinstance(domain.databases[name], SADatabase)` with a capability check such as `DatabaseCapabilities.SCHEMA_MIGRATIONS in domain.databases[name].capabilities`. A custom adapter subclasses `RegisterLookupMixin` and `DatabasePort`, or the sub-protocol for each capability it declares, and sets `name`, `domain` and `config`. An adapter with schema migrations subclasses `SchemaMigrationDatabasePort`, renames `_schema_migrator()` to `schema_migrator()` and implements the `metadata` property. Adapter code calls `owns(domain, name, cls)` from `protean.infra.database` in place of `self.owns(cls)`. |
| **An entity takes no `database` option**                                                 | `database=` or `provider=` on an entity raises `ConfigurationError` at registration, or at class creation for a class keyword. Reading an entity's `meta_.database` before `domain.init()` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Remove `database=` and `provider=` from each entity. Set `database` on the aggregate only. `domain.init()` gives the entity its aggregate's database.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **The table name is set on a database model**                                            | `schema_name=` on an aggregate, entity or projection raises `ConfigurationError` at class creation, or when the decorator or `register()` runs. `meta_.schema_name` holds the name derived from the class name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves `schema_name=` from the element to a database model. Read the table name from `domain.repository_for(Order)._dao.schema_name`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Raw SQL indexes are declared on a database model**                                     | An `Index.from_sql(...)` entry in the `indexes` of an aggregate, entity or projection raises `IncorrectUsageError` at registration. A portable `Index(...)` on a database model raises the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves each `Index.from_sql(...)` entry to the `indexes` of the element's database model. Keep portable `Index(...)` entries on the element.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A loaded child links to the loaded parent object**                                     | A child loaded with its aggregate holds the loaded parent in its `Reference`, so `post.comments[0].post is post` is true. A change through `comment.post` changes `post`. A child invariant that reads a parent field runs on load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Check code that changes a loaded child's parent link and expects the parent to stay as it was.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A loaded `HasOne` child is unchanged**                                                 | Saving a loaded aggregate with no field change, no added or removed child and no raised event writes nothing and leaves `_version` as it was, also when it has a `HasOne` child.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Change a field on the aggregate before the save to advance `_version` or keep the version check. Change a field on the `HasOne` child to rewrite it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A child with `via` stores one link to its parent**                                     | A child that declares the `via` field of a `HasMany` or `HasOne`, such as `writer_uuid`, no longer gets the default `<reference>_<identifier>` field, such as `writer_id`, unless another field of the same parent links through that name. With no `via`, a `HasMany` or `HasOne` field links through `<parent>_<identifier>`, and an annotated field such as `posts: list[Post]` links through `<parent>_id`. `attributes()` and the child's table leave the dropped field out. A query that names the dropped field raises `KeyError`. `post.writer_id` and `writer.filter_posts(writer_id=...)` raise `AttributeError`, and `Post(writer_id=...)` raises `ValidationError`. An `Index` that names it, or a database model that renames it, raises `IncorrectUsageError`. A SQLAlchemy model that declares it with no new name, such as `writer_id = sa.Column(sa.String)`, raises `IncorrectUsageError` when an annotated field of the parent holds the child and sets `via`, as in `posts: list[Post] = field(via="writer_uuid")`. Protean adds the `via` field of an annotated field to the child, and `domain.init()` raises `IncorrectUsageError` when the child declares it too. When no annotated field does so, a model registered before `domain.init()` can raise no error. The table then keeps a column that Protean never fills. When no other field of the parent holds the child, assigning `post.writer` writes `writer_uuid`. `Post(writer=writer)` raises `ValidationError` when the `via` field refuses the identifier. When two fields of one parent hold the child through different links, adding a child to one field clears its other link, unless the other field holds the child too or the link is a declared field that is frozen or takes no `None`. Assigning `None` to `post.writer` clears each link that holds an identifier. It raises `ValidationError` when one of those links, or the link that assigning a parent writes, is a declared field that is frozen or takes no `None`. | Read and filter on the `via` field. Remove the old field from indexes and database models. To set the column type of the link, declare the `via` field on the database model. On a SQL database, drop the old column from the child's table, as in `ALTER TABLE post DROP COLUMN writer_id`. Keep the column when another field of the same parent links through it. In that case, a stored row can hold the identifier in both columns and load in both fields. Decide for each such row which field holds the child, because a child added through the `via` field and a child moved out of it look the same. Set the default column to `NULL` when the `via` field holds the child. Set the `via` column to `NULL` when the other field holds it. A `via` field that takes no `None` refuses that value on load, so change its type to accept `None` first.           |
| **Adding or removing a `HasMany` child advances the version**                            | A save of a state-stored aggregate that only adds or removes `HasMany` children, at any depth, now writes the aggregate's row and advances `_version`. It also refreshes the aggregate's `timestamp(on="save")` and `auto_now` fields. When two callers load the same aggregate and each adds or removes a child, the second save raises `ExpectedVersionError`. Before, both saves could be stored, and together break an invariant that each one passed. With `fact_events=True`, such a save now raises a fact event, also when the method raises an event of its own.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Command and event handlers retry the conflict by default. Elsewhere, load the aggregate again and repeat the change when `ExpectedVersionError` is raised. Check that consumers of the fact events accept the additional events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **A fact event holds the stored timestamps of child entities**                           | The repository raises the fact event of a state-stored aggregate after it saves the child entities. The `auto_now` and `auto_now_add` fields of each child in the event hold the stored values. In 0.18, a new child held `None` in these fields, and an edited child held its previous `auto_now` value. An event enricher now runs on the fact event after the child entities are saved, so the save does not store a change that the enricher makes to a child entity. When the save of a child entity or the enricher raises, the aggregate holds no fact event for that save. When the caller catches the error inside a Unit of Work that commits, the child entities already saved stay stored, and no fact event is stored for them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Remove code in a fact event consumer that expects `None` or the previous value in these fields. Move a change to a child entity out of an event enricher into the method that changes the aggregate. When the save of a child entity or the enricher raises, repeat `repository.add()` with the same object to raise the fact event.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A projection's `order_by` option sorts its queries**                                   | A projection query with no `order_by()` call sorts by the projection's `order_by` option. `domain.init()` raises `IncorrectUsageError` for an `order_by` value that is not a tuple or list, or names no field a query can use. It also raises for an entry that names a value object, `List` or `Dict` field. On SQLAlchemy, rows with equal sort keys come back in an undefined order, so `offset()` pages can repeat or skip them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove the option, or call `order_by()` on a query that needs another order. Pass a tuple, such as `order_by=("n",)`, in place of a string. For a value object field, name one of its attributes by its path, such as `address__street`. Add the identifier as the last key, such as `order_by=("status", "id")`, to page through the rows in a stable order.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **An in-place change to a `List` or `Dict` field is saved**                              | On an aggregate or entity, an in-place change such as `order.tags.append("rush")` marks the entity changed, and the next save stores it. A change that breaks a field rule or an invariant raises `ValidationError`. A shallow copy of an entity that has joined an aggregate runs its invariants on such a change. Any other entity that has never joined an aggregate skips them. After construction, an in-place change inside an invariant runs the invariants again. An invariant that makes such a change on every run repeats until Python's recursion limit stops it. `type(order.tags) is list` returns `False`, because the field holds a subclass of `list` or `dict`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Wrap a series of changes that passes only as a whole in `atomic_change`. Move an in-place change out of an invariant into the method that changes the aggregate. Use `isinstance()` in place of `type(...) is list` or `type(...) is dict` checks on these fields.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **An in-place change to a set field or to a projection field is saved**                  | On an aggregate or entity, an in-place change to a `set` field, such as `order.labels.add("rush")`, marks the entity changed, and the next save stores it. On a projection, an in-place change to a list, dict or set field, such as `view.tags.append("rush")`, does the same. A change that breaks a field rule, a `frozen` flag or an invariant raises `ValidationError`. A shallow copy of an entity that has joined an aggregate runs its invariants on such a change. Any other entity that has never joined an aggregate skips them. A `set` change outside an `@apply` method of an event-sourced aggregate raises `IncorrectUsageError`. A call that leaves the value equal, such as `add()` of an item the set holds, also counts as a change: it marks the element changed, and a frozen field refuses it. `setdefault()` with a key the dict holds is the exception: it does not mark the element changed, and a frozen field accepts it. After construction, an in-place `set` change inside an invariant runs the invariants again. An invariant that makes such a change on every run repeats until Python's recursion limit stops it, also when the set already holds the item. A change to a copy of a projection from `copy.copy(view)` or `view.model_copy()` no longer marks `view` changed, and saving the copy no longer marks `view` saved. A copy of a child entity has its own state in the same way. `type(order.labels) is set` and `type(view.tags) is list` return `False`, because the field holds a subclass of `list`, `dict` or `set`.                                                                                                                                                                                                                                                                                                                                                                                                                                                   | On an aggregate or entity, wrap a series of changes that passes only as a whole in `atomic_change`. On a projection, build the final value and assign it once. Move an in-place change out of an invariant into the method that changes the aggregate. On an event-sourced aggregate, raise an event and change the set in its `@apply` method. Use `isinstance()` in place of `type(...) is set`, `type(...) is list` or `type(...) is dict` checks on these fields.                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A failed write undoes the changes of its `pre` invariants**                            | When a write to an aggregate or its child entity fails a check, the field and association changes that an `@invariant.pre` method made for that write, including a field it deleted, are undone too. The events raised on the aggregate during the failed write are discarded. They stay when an `@invariant.post` method saved the aggregate in that write and the save was not rolled back before the write failed. A change that the method made to another aggregate stays. So does a change it made when an `atomic_change` block started.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Make a change or raise an event that must outlast a failed write in a separate step before that write.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A shallow copy of an aggregate has its own state and events**                          | On a copy from `copy.copy(order)` or `order.model_copy()`, a write to the copy itself that breaks an invariant raises `ValidationError`. A new value for a simple field on the copy no longer marks `order` changed, and an event raised on the copy no longer reaches `order`. `add_<field>()` and `remove_<field>()` on the copy no longer change which children `order` holds in memory. The copy still holds the same child entities, so a change to one of these children shows on both. `order` stays the root of each child until your code adds or assigns that child to the copy. A write to a shared child therefore runs the invariants of `order`, and an event raised through a shared child goes to `order`. Saving the copy does not store that event. On a copy of an event-sourced aggregate, an `@apply` method that changes a field of a shared child, or adds or assigns the child to the copy, raises `IncorrectUsageError`. An annotated field such as `list[Item]` with `via` can add a second link to a child class that another field of the aggregate holds. Removing a shared child of that class from the copy then clears the child's link to `order`. The next save of `order` stores the cleared link.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Change `order` itself, and raise its events on it, where the code relied on the copy to do so. Use `copy.deepcopy(order)` when the code changes children, removes them, or raises events through them on the copy. Wrap a series of writes to the fields of the copy that passes only as a whole in `atomic_change(copy)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A shallow copy of a child entity belongs to no aggregate**                             | A copy of a child entity from `copy.copy(item)` or `item.model_copy()` has no aggregate. When `item` has joined an aggregate, an assignment to a simple field of the copy runs the invariants of the item, and raises `ValidationError` when one of them fails. The assignment no longer runs the invariants of `order`, the aggregate that holds `item`, and `atomic_change(order)` no longer defers the checks on the copy. An invariant of the item that reads an attribute of `self._owner` raises `AttributeError` on the copy, because `_owner` is `None`. An `@apply` method that assigns fields of a copy one at a time raises `ValidationError` when a value in between breaks an invariant of the item. This also happens on replay, so an event stream that loads in 0.18 can fail to load. Outside an `@apply` method, an assignment to a copy of an entity of an event-sourced aggregate still raises `IncorrectUsageError`. `raise_()` on the copy raises `ConfigurationError`, where the event used to reach `order`. The copy still holds the same child entities as `item`. When your code adds or assigns one of these children to the copy, a later change to that child no longer runs the invariants of `order`. The save of `order` can then store a value that its invariants refuse, and the next load raises `ValidationError`. In an `@apply` method, adding or assigning such a child to the copy raises `IncorrectUsageError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Change `item` itself where the code relied on the invariants of `order`. In an `@apply` method, assign the fields on `item`, or pass values that are valid only together in one call, such as `item.model_copy(update={"low": 10, "high": 20})`. Raise the event on `item` or on `order`. When `order` is not event-sourced, use `copy.deepcopy(item)` for a copy whose children the code changes. That copy belongs to a copied aggregate.                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A custom SQL column receives a typed dict in its JSON form**                           | A custom database model maps a `dict[str, T]` field to its own column type, such as a `TypeDecorator`. The column type now receives `datetime.time`, `datetime.date`, `datetime.datetime`, `datetime.timedelta`, `decimal.Decimal`, `bytes`, `uuid.UUID` and Enum values as text or the Enum's value. A column type that calls a method of the Python value, such as `isoformat()`, fails on save, in `update_all()` and in `claim()`. `update_all()` and `claim()` also pass a list to a custom column type in its JSON form, as a save already does.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Remove the custom column type, or make it take the [JSON forms](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A `Custom` set field refuses a list item that JSON cannot hold**                       | `update_all()` and `claim()` raise `ValueError` when a list or a tuple given for a `Custom` set field, such as `Custom(set[Any])`, holds NaN or infinity. They raise `TypeError` when an item is of a type that JSON cannot hold. A save and a `set` value raise the same errors.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Remove the item from the list before the call, or replace it with a value that JSON can hold.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A database class names its model class**                                               | `databases.get()` raises `ConfigurationError` for a database class that sets no `database_model_class`, and the domain cannot use it. A class that subclasses a built-in database class inherits the attribute.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Set `database_model_class` to the model class of the adapter, such as `MemoryModel` for a class that delegates to `MemoryDatabase`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A rename on a database model needs `database_type`**                                   | A database model that declares `name = sa.Column("full_name")` or `name = "full_name"` with `database_type` unset raises `IncorrectUsageError`. The message names the model, the attribute and `database_type`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Set `database_type` to the database type the rename serves.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A string attribute on a memory or Elasticsearch model renames its field**              | On a model with `database_type="memory"` or `"elasticsearch"`, a class attribute such as `name = "full_name"` sets the stored name that `stored_names()` reports for the field `name`. Elasticsearch stores the value under `full_name`. The memory adapter keeps the value under `full_name` too. Protean removes the attribute from the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Remove each string attribute that is not meant as a rename.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A string attribute on a SQLAlchemy model is refused**                                  | A model with a SQLAlchemy `database_type` that declares a class attribute such as `name = "full_name"` raises `IncorrectUsageError`. The message names the model and the `sa.Column("full_name")` form.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Remove the string attribute, or rename the column with `name = sa.Column("full_name")`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **An unknown name on a database model of an entity raises at `domain.init()`**           | A database model can declare a name that its entity does not have. When the model registers before Protean adds the links of the entity, registration accepts it. The next `domain.init()` or `domain.check()` adds the links and raises `IncorrectUsageError`. In 0.18, a model whose `part_of` is a class raised the error at registration. For a name other than the default name of a link, the message is the same. A column type declared with no new name, under the default name of a link that an annotated field [names with `via`](#a-child-with-via-stores-one-link-to-its-parent), raises a message that lists the links of the child.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Correct the name, or remove the attribute. In a test that expects the error from `domain.register()`, call `domain.init()` inside the `pytest.raises` block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A renamed SQL column takes NOT NULL and UNIQUE from its field**                        | On a SQLAlchemy model, `name = sa.Column("full_name", sa.String(50))` creates a NOT NULL column when the field `name` is required, and a UNIQUE one when the field is unique. In 0.18 the column accepted NULL and duplicates. An existing table keeps its constraints until you migrate it. A column that states `nullable` or `unique` keeps what it states.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | To keep the 0.18 column, declare `name = sa.Column("full_name", sa.String(50), nullable=True, unique=False)`. To take the constraints, first fill the NULL values and remove the duplicates in the column. Then, on a database under schema migrations, run `protean db migrate`, review the migration it generates, and run `protean db upgrade`. On any other database, add the constraints with your own SQL.                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

### IR and schemas

| What changed                                                                              | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Generated `.proto` files import each other**                                            | `protean schema generate --format protobuf` writes each value object and entity that the domain registers to its own file, and other files import it. A file nests the definition of a value object that Protean built from an entity or another value object and the domain does not register, and of a registered one that [shares its name](https://docs.proteanhq.com/dev/reference/cli/schema/#shared-names) in that file. A file in an import cycle nests the other members of the cycle. Referenced types carry their full name with a leading dot. Two elements that map to one file make the command fail.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Pass `-I <output>/schemas` to `protoc`. Point generated code that used a copied type at the type's own full name, such as `shared.kernel.Money`. Rename one of two classes that clash.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Generated JSON Schema and Avro files refer to each other**                              | `protean schema generate --format json` and `--format avro` write a `$ref` or a full record name for each referenced value object and entity that has its own file. A file defines a value object that Protean built from an entity or another value object and the domain does not register, and a registered one that [shares its name](https://docs.proteanhq.com/dev/reference/cli/schema/#shared-names) in that file. An Avro file in a cycle defines the other members of the cycle. A validator or parser that loads one file alone fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Give the JSON Schema validator every file of the tree. Parse referenced Avro files first, such as with fastavro's `load_schema_ordered()` ([Schema generation](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/#references-between-written-files)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **The standalone `.proto` generators are deprecated**                                     | `generate_proto_schemas()`, and `generate_proto_schema()` without `import_path`, emit `RemovedInProtean021Warning`. Both raise `ValueError` when two copied classes share a name or a copied class has the element's name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Write the files with `write_schemas(domain.to_ir(), output_dir, fmt="protobuf")` or `protean schema generate --format protobuf`. Rename one of two classes that share a name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **The `min_versions_before_removal` setting is deprecated**                               | Loading a `.protean/config.toml` that sets `min_versions_before_removal` under `[compatibility.deprecation]` emits `RemovedInProtean021Warning`. The setting never had an effect. `CompatConfig(min_versions_before_removal=...)` raises `TypeError`, and reading the attribute raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Delete the key from `.protean/config.toml` and the argument from `CompatConfig()` calls. Set `removal` in `deprecated={...}` to the version in which the removal is due.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Avro schemas no longer mark `Identifier` fields as `uuid`**                             | Generated Avro schemas write every `Identifier` field as a plain `string` with no `uuid` logical type. A schema registry sees a changed type, and Avro readers get a string.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Re-register the schemas after you check the subject's compatibility mode. Parse the string into a UUID where code needs one.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Deprecation versions must be strings**                                                  | `deprecated=` on an element, a field or a `FieldSpec` raises `ConfigurationError` when `since` or `removal` is a number. `diff_ir()` raises on a malformed `deprecated` block in either IR, and `protean ir diff` exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Quote every `since` and `removal` version, such as `"0.20"`. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **The IR's `$schema` URL moved**                                                          | New IR files name `https://docs.proteanhq.com/assets/ir/v{X}/schema.json` as `$schema`. Each IR schema file's `$id` moved to the same URL. `protean ir check` and `protean ir diff` ignore `$schema`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | None. If a tool of yours matches the `$schema` value, make it accept both URLs.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **The CLI envelope and scaffold schemas name their published URL**                        | The CLI result envelope schema's `$id` is `https://docs.proteanhq.com/assets/cli/v0.1.0/envelope.schema.json`, and the scaffold ChangePlan schema's is `https://docs.proteanhq.com/assets/scaffold/v0.1.0/schema.json`. `--json` output does not change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Use the new URL where a tool loads either schema by its `$id` or keeps it in a schema registry under that `$id`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **New in `ir diff`: value type changes on `Dict` and `List` fields**                      | `ir diff` reports adding, changing or removing the value type of a `Dict` or `List` field as a breaking `field_type_changed`. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Review each reported value type change. Rows stored while the field was untyped can fail to load once it is typed ([Dict and List value types](https://docs.proteanhq.com/dev/reference/compatibility/#dict-and-list-value-types)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **New in `ir diff`: stored name and `None` changes are breaking**                         | When both IRs are v0.5.0 or later, `ir diff` checks the stored names of an aggregate that is not event-sourced, of its entities and of a projection. It reports a breaking `stored_name_changed` when a field there keeps its name and gets another column or document key, or when the table gets another name. It reads `referenced_as` only on an element with a database model, so on any other element it does not report a `referenced_as` that you add or change. A rename there with `renamed_from` was a safe `field_renamed`. Between two such IRs, the rename of a field with a column is now breaking unless the element has a database model and each of its database models keeps the old stored name. `ir diff` compares a database model that only one IR holds with the field's default stored name in the other IR. So the rename can also be breaking when you remove a database model or rename its class, or when you add one and the baseline stored the old field under another name than its default, such as a `referenced_as`. Between two such IRs, when a single value object field of a saved element gets another value object class, `ir diff` compares the attributes of the two classes. It reports a lost attribute as a breaking `field_removed`, an added required attribute with no default as a breaking `required_field_added`, and an attribute of another type as a breaking `field_type_changed`. `ir diff` also reports a breaking `field_made_non_nullable` when a field other than a `Reference`, or the items of a collection, stop accepting `None` and the type, value type and `Decimal` shape stay the same. It makes no such report for a field that is `@computed` in the newer IR. A published event gets a `contract_field_made_non_nullable` entry. When either IR is older than v0.5.0, `ir diff` compares no stored names and no table names, and it checks `None` by the rules in [Comparing with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir). Under `strictness = "strict"`, `ir diff` exits 1 and the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Give the renamed field its old stored name in every [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) of the element, or rename the column in a database migration. Fill stored `None` values before you deploy a field that refuses them. See [Stored names](https://docs.proteanhq.com/dev/reference/compatibility/#stored-names) and [Fields that accept `None`](https://docs.proteanhq.com/dev/reference/compatibility/#fields-that-accept-none).                                                                                                                                                                                                                                                                                                                                                                    |
| **New in `ir diff`: stricter field checks and changed invariants are breaking**           | On an aggregate, an entity, a value object or an event, `ir diff` reports a breaking `field_check_tightened` when a field's length, bound, `pattern`, `choices` or `unique` gets stricter, and a breaking `field_validator_changed` when a validator is added or changed. On an aggregate, an entity or a value object, it reports a breaking `invariant_added` or `invariant_changed`. A published event gets a `contract_field_check_tightened` entry. In 0.18, `ir diff` did not rate any of these changes as safe or breaking. When either IR is older than v0.5.0, `ir diff` compares no validators. An option that an older baseline does not record counts as added, such as the `max_length` of 36 on an `Identifier(identifier=True)` field. The exception is the `max_length` of 36 on an `Auto` identifier or on the added `id`. It does not count as added when the baseline's domain has the `identity_type` `string` and the `identity_strategy` `uuid`, and the baseline records no `increment` and no `default` on the field. Under `strictness = "strict"`, `ir diff` exits 1 and the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Correct the stored data that breaks a new rule before you deploy it. For an event, bump `__version__` and register an upcaster. See [Field checks, validators and invariants](https://docs.proteanhq.com/dev/reference/compatibility/#field-checks-validators-and-invariants).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **New in `ir diff`: moving an event's Protobuf field numbers is breaking**                | `ir diff` reports a breaking `field_number_changed` when an event keeps its `__version__` and a kept field gets a different Protobuf number. A gate on `protean ir diff` or the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Bump the event's `__version__` and register an upcaster for the old version, which may return the payload unchanged ([Breaking change rules](https://docs.proteanhq.com/dev/reference/compatibility/#breaking-change-rules)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **The IR schema is now v0.4.0, and schemas type a `Dict` of value objects**               | `protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails. `protean schema generate` types a `Dict` of value objects as a map of that value object. A Protobuf field that refers to a value object whose name ends in `Entry`, such as `LedgerEntry`, names it by its full name. A nested message that shares its name with the hidden entry message of a map field in the same message gets a trailing underscore, such as `LedgerEntry_`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **The IR schema is now v0.5.0, and a field's kind follows what it holds**                 | `protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails. Field entries change `kind` and `type` by the [kind and type table](#ir-field-entries-before-and-after). A field that accepts `None` carries `"nullable": true`. `invariants.pre` and `invariants.post` hold `{"name", "hash"}` entries in place of method names. A field annotated with an `Enum` carries `choices` and `enum_type`, and a `has_many` field carries its declared `min_length` and `max_length`, so `protean ir diff` against a v0.4.0 baseline lists changed attributes on those fields. On an aggregate, an entity, a value object or an event, it reports each added `choices` or length as a breaking `field_check_tightened` when the field's type stays the same. The exception is the `max_length` of 36 on an `Auto` identifier or on the added `id`, which it does not report when the baseline meets the conditions in [Comparing with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir). A field annotated with an `Enum` of `int` values changes from `String` to `Integer`, so it reports only a breaking `field_type_changed`. A value object held by a list or set on a command, an event or a value object joins a cluster. Against a v0.4.0 baseline, `protean ir diff` reports a breaking `field_type_changed` for each other type or value type that names another value, such as the type `String` to `UUID` or the value type `time` to `Time`, and a breaking `element_removed` for each value object that moves into a cluster. A field of type `Text`, `Status` or `Identifier` in the baseline compares as the type it is stored as, so a change such as `Text` to `String` is not reported. A field of type `Auto` in the baseline compares as `String`. The `int` field that replaces an `Auto(increment=True)` field therefore reports a breaking `field_type_changed`. An `auto(identifier=True)` field annotated `int` or `uuid.UUID` that replaces an `Auto(identifier=True)` field reports it too. An identifier field of type `Identifier` in the baseline, and the added `id`, compare as the type that the domain's `identity_type` gives. In a domain whose `identity_type` is `integer` or `uuid`, an unchanged `Identifier(identifier=True)` reports a breaking `field_type_changed`, because the v0.5.0 IR records it as `String`. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails. `protean check` can report new `UNBOUNDED_INDEXED_STRING` warnings for an indexed `Identifier` field, a `Status` field over string values, or a `bytes` field, each with no `max_length`. An `Identifier` that is the identifier and holds generated UUID text gets no warning, because the IR records `max_length: 36` for it. An indexed `Status` field over integer values no longer gets the warning. On a domain whose `identity_type` is `integer`, `protean schema generate` writes the added `id` of an aggregate, an entity or a projection, the copy of the added `id` in a fact event or in a value object built with `value_object_from_entity()`, and each `auto()` field annotated `int`, as an integer: `integer` in JSON Schema, `long` in Avro and `int64` in Protobuf. In 0.18 it wrote the added `id` as a string, and the JSON Schema rejected the payload. Avro `long` and Protobuf `int64` hold 64 bits. On the `uuid` identity strategy, a generated integer has up to 128 bits and fails to encode in either format. An `Auto()` field stays a string. In JSON Schema, `maxLength` 36 is new on an identifier of an aggregate, an entity or a projection that declares no `max_length` and gets its value from the `uuid` identity strategy. It applies to the added `id`, an `Auto` identifier and an `Identifier` identifier when the `identity_type` is `string`, and to each `auto()` identifier annotated `str`. An added `id` that holds a `uuid.UUID` gets the `uuid` format in JSON Schema and the `uuid` logical type in Avro. `protean schema generate` writes a `uuid.UUID` field with the `uuid` format, a `bytes` field with `base64` encoding, and a set as an array of unique items. `--format avro` gives a `uuid.UUID` field the `uuid` logical type, and `--format protobuf` writes a `bytes` field as `bytes` and a typed `Dict` of scalars as a map of the value's Protobuf type, such as `map<string, int64>` for `dict[str, int]`. | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Update each tool that reads `kind` or `type` from the IR by the [kind and type table](#ir-field-entries-before-and-after). Update each tool that reads invariant names to read `name` from each entry. Review each break that `protean ir diff` reports against the [kind and type table](#ir-field-entries-before-and-after). Give each newly flagged indexed field a `max_length`, and take a flagged `bytes` field out of the index. Register the new generated schemas with every registry and consumer that holds the old ones, including the schema of each element with an integer identifier. For Avro or Protobuf with an integer identifier, use an identity function that returns integers of at most 64 bits ([`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type)). |
| **Generated schemas accept `None` for a required field that accepts it**                  | `protean schema generate` gives a required field that accepts `None`, such as `maybe: str &#124; None` with no default, a `null` branch in JSON Schema and Avro. In Protobuf, the field gets the `optional` label, except that a list or set field stays `repeated` and a `Dict` field stays a `map`. In 0.18, its JSON Schema and Avro schema refused `None`. An Avro reader that resolves new data to the old schema fails on each record where the field holds `None`. In 0.18, every field that was neither required nor an identifier had a `null` branch. In 0.19, such a field loses it in JSON Schema and Avro when the field refuses `None`, unless it is a `Reference` field. Examples are `count: int = 0`, a `HasMany` field and an `auto()` or `timestamp()` field. The field also loses its `optional` label in Protobuf, if it had one in 0.18. A fact event's copy of the aggregate's identifier loses its `null` branch and its label too. The new schemas refuse `null` in such a field, and a reader on the new Avro schema fails on old data that holds `null` there. Avro keeps the static default of a field that is not required, such as `0`, and writes a field that accepts `None` and has a non-null default, such as `odd: str &#124; None = "a"`, as `["string", "null"]` with the default `"a"`. It writes a static default only when the field's Avro type can hold it ([Avro types and defaults](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields)). In 0.18 it replaced each of these defaults with `null`. `protean ir diff` can rate adding, removing or renaming a field that is not required and has no Avro default as unsafe for Avro. These fields have none when they refuse `None`: a `HasMany` field, an `auto()` or `timestamp()` field, and a field with a `default_factory` or a callable default. Adding one is not `BACKWARD`, unless an upcaster covers the version bump of its event. Removing one is not `FORWARD` when both IRs are at v0.5.0 or later. Renaming one with `renamed_from` is then `BACKWARD`. Against an IR older than v0.5.0, removing one stays `FULL`, because its 0.18 schema has the default `null`. Renaming one is then `FORWARD`, because the new schema also drops the `null` branch. Against an IR older than v0.5.0, an unchanged `count: int = 0` or `HasMany` field gives the Avro verdict `FORWARD`, and `protean ir diff` lists it in `avro_type_changes`. An unchanged field with a `default_factory` can report a breaking `field_made_non_nullable`, as `tags: list[str] = field(default_factory=list)` does, because 0.18 recorded no default for it. `generate_element_schema`, `generate_avro_schema` and `generate_proto_schema` read the element they receive as IR v0.5.0. An optional field from an older IR has no `nullable` key, so they give it no `null` branch.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)) before you run `protean schema generate --ir`, because an IR file from 0.18 does not record which fields accept `None`. If you pass an element from an older IR to one of the three single-element functions, take the element from the regenerated IR, or pass the whole IR to `generate_schemas`, `generate_avro_schemas` or `write_schemas`. Update each consumer to the new schema before a producer writes with it. Register the new generated schemas with every registry and consumer that holds the old ones.                                                                                                                                                                                                                                                                                                 |
| **Avro schemas type the values of a `Dict` of scalars**                                   | `protean schema generate --format avro` writes a typed `Dict` of scalar values as a map of the value's Avro type, such as `{"type": "map", "values": "long"}` for `dict[str, int]`. In 0.18 it wrote `{"type": "map", "values": "string"}`. A `dict[str, date]` field is a map of `date` values, and an Avro reader gets a date in place of a string. A `dict[str, datetime]`, an untyped `Dict()` and a `dict[str, Any]` keep `string` values.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Check the subject's compatibility mode first, because the new schema cannot read `date` values written with the old one. Register the new generated schemas with every registry and consumer that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **JSON Schema types the values of a `Dict` of scalars**                                   | `protean schema generate` writes the value type of a typed `Dict` of scalar values under `additionalProperties`, such as `{"type": "integer"}` for `dict[str, int]`. In 0.18 it wrote no `additionalProperties` for such a field, and the schema accepted a value of any type. The value that `to_dict()` writes for the field validates against the new schema. A field that the element takes from a Pydantic model that is not a Protean element can hold a union, such as \`dict\[str, int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | str\]`. The new schema of that field lists each type under `anyOf`, and so does the item schema of such a list or set, which in 0.18 accepted only the first type. A consumer that validates with the new schema rejects a value of another JSON type, such as `"x"`or`"1"`in a`dict[str, int]`. It rejects a malformed UUID, date or datetime string only when its validator checks formats. The schema of an untyped `Dict()`or a`dict[str, Any]`still has no`additionalProperties\`.                                                                                                                                                                                                                                                                                                                                                                                               |
| **Avro schemas write a `datetime` as a `string`**                                         | `protean schema generate --format avro` writes a `datetime` field and a `list[datetime]` item as `string`. In 0.18 it wrote `{"type": "long", "logicalType": "timestamp-millis"}`, and that schema refused a `to_dict()` payload that held a `datetime` value in one of those fields. An Avro reader gets the ISO 8601 string that `to_dict()` writes. A `dict[str, datetime]` stays a map of `string` values, as in 0.18.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Check the subject's compatibility mode first, because neither schema reads `datetime` values written with the other. Register the new generated schemas with every registry and consumer that holds the old ones. Parse the string where a consumer needs a `datetime`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Protobuf schemas write a `date` as a `string`**                                         | `protean schema generate --format protobuf` writes a `date` field and a `list[date]` item as `string`. In 0.18 it wrote `google.protobuf.Timestamp`, and a JSON payload with a date such as `2026-01-01` did not parse against that schema. A Protobuf reader gets the ISO 8601 string that `to_dict()` writes. A `dict[str, date]` stays `map<string, string>`, as in 0.18. A `datetime` field and a `list[datetime]` item stay a Timestamp. A `dict[str, datetime]` was `map<string, string>` in 0.18 and is `map<string, .google.protobuf.Timestamp>` now, by the [rule for typed `Dict` fields](#the-ir-schema-is-now-v050-and-a-fields-kind-follows-what-it-holds).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Register the new generated schemas with every registry and consumer that holds the old ones. If you exchange binary Protobuf data, update producers and consumers together, because the two types have different binary encodings. Read stored binary data with the old schema and write it again with the new one. Under the new schema, a stored `date` raises a decode error, except that 1970-01-01 reads as an empty string. Parse the string where a consumer needs a `date`.                                                                                                                                                                                                                                                                                                                                                                                                   |
| **The IR records each field validator, and a validator it cannot record raises**          | `domain.to_ir()` raises `IncorrectUsageError` for a validator object that keeps an `__init__` argument under another attribute name, whose `__init__` takes `*args`, or that holds an argument outside the types a field annotation accepts, such as a callable. The `protean ir` commands print the error and exit with a non-zero code. `protean check` reports the failed IR build as an error. The message names the validator, the field and the argument.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Store each `__init__` argument as an attribute of the same name, such as `self.limit = limit`. Pass the validator a value of a type a field annotation accepts in place of a callable ([Validator Entries](https://docs.proteanhq.com/dev/reference/ir-specification/#validator-entries)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **The IR records a value object on a command or event**                                   | Against an old baseline, `protean ir diff` reports a `ValueObject` field on a command or event, and a field annotated with a value object class, as a breaking type change from `String`. Under `strictness = "strict"`, it exits 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **A fact event's schemas list the fields of each child entity**                           | `protean schema generate` lists the fields of each child entity in the schemas of a fact event. In 0.18, those definitions were empty, such as `message ItemValueObject { }`. A command or event field declared with `ValueObjectFromEntity` gets a definition with the entity's fields. In 0.18, the schemas wrote a single value as a string. For a `List` or `Dict` of them, the 0.18 JSON Schema gave no item or value schema, and the Avro and Protobuf schemas wrote each item or value as a string. The IR entry of each such field gains a `fields` map, so the committed `.protean/ir.json` is out of date. `protean ir diff` between two IRs that hold these maps [reports a changed child field](https://docs.proteanhq.com/dev/reference/compatibility/#value-objects-built-from-an-entity) on the fact event, command or event too. When one schema would define two of these value objects with the same fully qualified name and different fields, generation fails with a `ValueError` that asks for distinct names.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones. Rename one of two entities that share a class name. For two copies of one entity, pass `name` to `value_object_from_entity()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Value objects held by a `Dict` on a message or by another value object join a cluster** | A value object's own `ValueObject` field shows in the IR as a `value_object` field, and `protean ir diff` reports a breaking `field_type_changed`. A value object that declares `part_of` and that another aggregate's field holds now joins its `part_of` aggregate's cluster, and `protean ir diff` reports a breaking `element_removed` for it. Under `strictness = "strict"`, `protean ir diff` exits 1 and the `protean-check-compat` hook fails. `write_schemas` moves that value object's schema files to the `part_of` aggregate's folder, and a Protobuf file that imports it imports the new path.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones. Rename one of two same-named value objects that land in one cluster, because `write_schemas` raises `ValueError: Several elements map to the same schema file` for them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Value objects outside every cluster get an IR section and schema files**                | The IR gains a top-level `value_objects` section for value objects that no cluster places, so the committed `.protean/ir.json` is stale. Each such value object gets its own files under `schemas/value_objects/`. Its Protobuf full name becomes `<vo-package>.<Name>` in place of `<holder-package>.<Holder>.<Name>`. `protean check` now reports `DEPRECATED_ELEMENT` for such a value object marked deprecated. Two such value objects with one class name make `protean schema generate` fail with `ValueError: Several elements map to the same schema file`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Run `protean schema generate` and register the new schemas with every registry and consumer that holds the old ones. Rename one of two such value objects that share a class name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **JSON Schema `$defs` keys are fully qualified names**                                    | Each `$defs` key in the JSON Schema from `protean schema show` and `generate_schemas()` is the referenced element's fully qualified name, such as `billing.Address`, and each `$ref` points to `#/$defs/<FQN>`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Look up `$defs` entries by fully qualified name. Regenerate committed schemas with `protean schema generate` and register them with every registry that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **JSON Schema accepts `null` in a collection that accepts `None`**                        | The generated JSON Schema accepts `null` for a list item, a set item or a value of a typed `Dict` when the annotation accepts `None`, such as \`list\[str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | None\]`or`dict\[str, str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Avro gives a nullable item a `null` branch, and Protobuf refuses it**                   | `protean schema generate --format avro` writes the item or value type of a list, set or `Dict` as `["null", <type>]` when that type is a union with `None`. For \`list\[str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | None\]`it writes`{"type": "array", "items": ["null", "string"]}`. In 0.18, no Avro schema accepted a `None`item. The Avro schema leaves out a static default of such a field when it holds an item other than`None`, such as `["x"]`. `protean schema generate --format protobuf`raises`ValueError`for such a field, because Protobuf cannot carry a`None`item. The message names the element and the field. The command then writes no file, and`schemas/`keeps the files of the last run.`--format all`raises too, after it replaces those files with the JSON and Avro files of this run. Neither command writes`ir.json\` when it raises.                                                                                                                                                                                                                                         |
| **The IR lists shared field types once**                                                  | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declared by annotation uses a name from a `type` statement, such as `type OrderId = str`. A field declared with a field function, such as `ref: OrderId = String()`, keeps its entry. For the other fields, the IR gains a `shared_types` section that holds the type and options of `OrderId`. An `order_id: OrderId` field names it in `shared_type` and no longer carries `type`, `target` or the options that `OrderId` declares. A `list[OrderId]` field names it in `content_shared_type`. `domain.to_ir()` raises `IncorrectUsageError` when two `type` statements with one module and name give different `shared_types` entries, such as two base types or two values of `max_length`. It also raises when a quoted type inside a shared type names different types in two elements.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). In each tool that reads field entries from the IR, except a custom lint rule, call `resolve_shared_types()` from `protean.ir.shared_types` first ([Resolving a field](https://docs.proteanhq.com/dev/reference/ir-specification/#resolving-a-field)). A custom lint rule receives an IR that Protean has already resolved. Rename one of two `type` statements that share a module and name. Write a quoted type inside a shared type without quotes when it names different types.                                                                                                                                                                                                                                                                                                                                  |
| **The IR keeps the type of list choices**                                                 | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declares its choices as a list of values that are not all strings. The IR keeps each choice's type and sorts the choices by value.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **The IR follows a handler's helpers for `invokes` edges**                                | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a handler calls an aggregate method through a module-level function or a private method called on `self`. The IR records those `invokes` edges under the calling handler method.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **The IR records the stored names of a database model**                                   | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when the domain has a database model, or a child entity that declares no `Reference` to its parent. The IR entry of each database model gains an `element` key that names the aggregate, entity or projection it stores. The entry also gains a `stored_names` map of domain name to stored name in any of these cases: the model renames a field, a field of its aggregate, entity or projection that is not a value object sets `referenced_as`, an attribute of a value object in a single value object field sets `referenced_as`, or a child field declared by annotation, such as `items: list[Item] = field(via="parent_ref")`, is the only field that holds the child and sets a `via` other than `<parent>_<identifier>`, such as `order_id`. When several fields hold one child, the map holds a link only when the model renames it or the child declares it as a field with `referenced_as`. The `Reference` that Protean adds to a child entity gains a `links` map, with or without a database model. The map gives the attribute that holds each link, such as `{"order_id": "order_id"}` for `items: list[Item]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **The IR keeps a Pydantic `gt` or `lt` bound exclusive**                                  | The IR writes a Pydantic `gt` bound as `greater_than` and an `lt` bound as `less_than`. Generated JSON Schema writes them as `exclusiveMinimum` and `exclusiveMaximum`, except on a `Decimal` field. `ResolvedField.min_value` and `max_value` stay `None` for them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)) and the schemas generated from it. Read `ResolvedField.greater_than` or `less_than` for these bounds. Write `field(greater_than=0)` in place of `Annotated[int, Field(gt=0)]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

### CLI

| What changed                                                                       | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **`ir diff` exits 3 for non-breaking changes and 2 for errors**                    | `protean ir diff` exits 3 for non-breaking changes only and 2 for a usage, load or config error, with the message on stderr. Under `strictness = "off"`, an IR that does not load exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Accept 3 as the code for safe changes in a CI gate. Treat 2 as a failed gate that needs fixing.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`upgrade --check` exits 1 for warnings and 2 for errors**                        | `protean upgrade --check` exits 1 for warning findings and 2 for a usage or environment error. Error messages go to stderr, and stdout stays empty under `--format json`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Read 1 as warnings found and 2 as a run that failed. Check the exit code to detect an error in place of parsing stdout as JSON.                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`check` exits 2 when the domain module raises at import**                        | When the domain module raises an error other than `ImportError` at import, `protean check` prints the error and exits 2. Seven other commands that load the domain print the error envelope and exit 2 under `--json`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Read exit code 2 from `protean check` as a domain that did not load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A domain module's output during a CLI load goes to stderr**                      | Output that a domain module or a custom lint rule writes to stdout while a CLI command loads the domain goes to stderr, in commands such as `protean check` and `protean ir show` and the MCP tools. The command's result stays on stdout.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Read a domain module's printed output from stderr, for example with `2>&1` or `2>domain.log`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A domain or IR load error goes to stderr**                                       | When the domain or `--ir` file fails to load, `protean ir show`, `schema show`, `schema generate`, `schema render` and `docs generate` write the error to stderr and leave stdout empty. The exit code stays 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Read the error from stderr, for example with `2>&1`. Capture stderr to keep a record, because `--log-config` handlers no longer receive the error.                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **`protean dlq replay` exits 1 when the replay fails**                             | `protean dlq replay` exits 1 when it prints "Failed to replay message". In 0.18 it exited 0.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | In a script, treat exit code 1 as a failed command and check the output for the reason.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`protean db drop` drops the tables of a SQL database**                           | `protean db drop` deletes the domain's tables and their rows. In 0.18 it left every table in place and still printed "Database tables dropped successfully." `domain.drop_database()` left the tables the same way when nothing had used them earlier in the process.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Remove `protean db drop` from a script that has to keep its data. `protean db setup` alone creates the missing tables.                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`protean new` drops the `migrate` target and lists empty folders**               | A project that `protean new` generates has no `migrate` Makefile target, so `make migrate` stops with "No rule to make target". The `--dry-run` list and the `create_project` return value include empty folders with a trailing `/`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Run `make db-migrate m="message"` and `make db-upgrade` on a SQL project ([Schema migrations](https://docs.proteanhq.com/dev/reference/cli/project/new/#schema-migrations)). Skip or handle list entries that end in `/`.                                                                                                                                                                                                                                                                                                                                                              |
| **`protean check` reads imports inside a method**                                  | `protean check` resolves names imported inside a method, so a domain that imports inside methods can get new or fewer findings. `protean ir check` reports a materialized IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Run `protean check` and fix or suppress each new finding. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`protean check` reports a `__post_init__` method**                               | `protean check` reports the warning `POST_INIT_NEVER_CALLED` for each concrete element that defines or inherits `__post_init__`. At the default `[lint].level = "warn"` the run exits `1`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | On an aggregate, entity or value object, move each validation rule into an `@invariant.post` method. On a command, event, query, projection or process manager, state the rule as a field option such as `max_length` or `choices`. A field with no default is required. Move other setup into a field default or into the code that creates the element, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#post-init-never-called). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                       |
| **`protean check` reports an Enum field compared with a raw value**                | `protean check` reports the warning `ENUM_COMPARED_WITH_RAW_VALUE` for each method comparison of an Enum field with a raw value, such as `self.status == "shipped"`. At the default `[lint].level = "warn"` the run exits `1`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Compare the field with the member the message names, such as `self.status == OrderStatus.SHIPPED`, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#enum-compared-with-raw-value). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                        |
| **`protean check` reports a plain alias used as a field type**                     | `protean check` reports the warning `PLAIN_ALIAS_FIELD_TYPE` for each field whose type uses a plain alias such as `CustomerId = str`. Apart from `dict` keys, the alias is built only from simple types and collections. A module in the domain's folder assigns it. [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#plain-alias-field-type) lists the main forms that the check skips. At the default `[lint].level = "warn"` the run exits `1`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Write the `type` statement the message names, such as `type CustomerId = str`, or suppress the finding. When the field needs a new declaration too, the message gives it, and you write both lines. An example is \`customer_ids: list\[CustomerId                                                                                                                                                                                                                                                                                                                                     |
| **`protean check` reports a value object that does not match its entity**          | `protean check` reports the warning `VALUE_OBJECT_ENTITY_MISMATCH` for each entity field that a value object passed to `from_value_object()` lacks or declares with a different type or limit. It skips the `id` that Protean adds, an `auto()` field, a field with `auto_now` or `auto_now_add`, a `timestamp()` field, a `@computed` field, and the link from a child entity to its parent. At the default `[lint].level = "warn"` the run exits `1`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Declare the field on the value object with the entity's type and limits, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#value-object-entity-mismatch). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                  |
| **`protean check` reports cycles through shared identity types**                   | `protean check` reports the warning `CIRCULAR_CLUSTER_DEPENDENCY` when aggregates link to each other through fields of a type declared with a `type` statement, such as `order_id: OrderId`. In 0.18 it followed only `Reference` fields. A field declared by annotation adds a link when the other aggregate declares its identifier with the same type and `auto()` or `field()`, such as `order_id: OrderId = auto(identifier=True)`. With `type OrderId = str`, the field adds no link when it or the identifier is declared with a field function, such as `order_id: OrderId = Identifier()`. When `OrderId`, or a shared type it is built from, holds a `field()`, that declaration raises `IncorrectUsageError`. At the default `[lint].level = "warn"` the run exits `1`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                     | Replace one direction of the cycle with a domain event or a process manager, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#circular-cluster-dependency). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                               |
| **`HANDLER_PERSISTS_AND_CALLS_OUT` follows each run of a method**                  | `protean check` follows the runs of a method, where it compared source positions before. It no longer reports a persist and an external call on separate runs, such as an `if` branch and its `else` branch outside a loop. It no longer reports a comprehension that persists each item of one external response. It newly reports a loop that calls out, persists and can start another iteration. It newly reports an external call that runs after a `repository_for(...)` call in the same expression, such as one in its own arguments or in the iterable of its comprehension. When a domain's findings change, `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                     | Split each newly reported method, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#handler-persists-and-calls-out). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                       |
| **`protean check` no longer reports `VALUE_OBJECT_MUTABLE_FIELD`**                 | `protean check` reports no finding for a list, dict or set field on a value object, because [these fields refuse in-place changes](#list-dict-and-set-values-of-value-objects-and-messages-refuse-in-place-changes). At the default `[lint].level = "warn"`, a run whose only findings were this warning exits `0`, where it exited `1` before. `DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Remove code that reads `DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD`. Keep or delete a `suppress_checks` or `[lint.suppressions]` entry that names the code. The domain initializes with or without the entry.                                                                                                                                                                                                                                                                                                                                                                           |
| **`protean new` and `protean add` write the class form**                           | `protean new` and `protean add` write each element with a base class and class keywords and no domain import. Each new slice has an `identity.py` with the aggregate's identity type. The aggregate declares its identifier under its own name, such as `example_id`, and has no `id`. `generate_slice_plan()` called with three positional arguments, or with no `project_root`, raises `TypeError`. `emit_model()` raises `ModelEmitError` for a slice that `protean add` writes, because its identity type and `auto()` identifier have no text form. `protean add` exits `2` in a project with `identity_strategy = "function"` and `identity_type = "string"`.                                                                                                                                                                                                                                                                                                                                                                    | Drop the `domain_var` argument from `generate_slice_plan()` calls, and pass the project's folder as `project_root=`. Remove `id` and `<slug>_id` from the aggregate in a `--from-model` file. Where `protean add` refuses the identity settings, write the slice by hand and give the identifier a `max_length`. See [what the slice generator refuses](https://docs.proteanhq.com/dev/reference/cli/project/add/#what-the-slice-generator-refuses). Rename an element that clashes with a name the generated module imports. Files written by earlier releases keep their decorators. |
| **The agent skills and rules teach the class form**                                | Files that `protean dx install` or `protean new` 0.18 wrote still teach the domain decorators. The skills of the 0.18 Claude Code plugin teach the decorators and the old field functions. Each example file `assets/<stem>.py` of a skill is now a folder `assets/<stem>/`. In the `generate-test-scaffold` skill, each example folder has a `tests/conftest.py`, which imports the domain from `myapp.domain`. The skill no longer has the shared `assets/conftest.py`, which read the domain from the test module.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Run `protean dx refresh`. The refreshed `AGENTS.md` names a domain decorator only in its `UNSUPPORTED_ELEMENT_CLASS` rule. Claude Code plugin users run `claude plugin marketplace update proteanhq`, then `claude plugin update protean@proteanhq`. Change prompts and scripts that name `assets/<stem>.py`.                                                                                                                                                                                                                                                                          |
| **The teaching skills declare money as `Decimal`**                                 | The 0.18 skills declare most money fields as `Float`. The 0.19 skills declare a money field as `Decimal` with `field(precision=19, scale=4)`, and the `Money` that `refactor-extract-value-object` generates multiplies by an `int` or a `Decimal`. Code that an agent adds next to a `float` amount can raise `TypeError`, because Python does not combine a `Decimal` with a `float`. A `Decimal` field at scale 4 rejects a value with more than four decimal places.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Existing code needs no change. To move a field from `float` to `Decimal` on a relational database, write a migration that changes the column to a numeric type. Write a factor as `Decimal("0.08")`, and compare a total with `Decimal("59.98")`.                                                                                                                                                                                                                                                                                                                                      |
| **`protean upgrade-check` is now `protean upgrade --check`**                       | `protean upgrade-check` is removed. `protean upgrade --check <path>` lists old forms as `warning` findings and exits `1`. It runs the readiness checks only with `--domain`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Change scripts and CI jobs to `protean upgrade --check . --domain=my_app`. Pass `--domain` with `--opportunities` or `--pinned-version` too. See the [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md).                                                                                                                                                                                                                                                                                                                                     |
| **`protean upgrade` rewrites decorators and `register()` options**                 | `protean upgrade <path>` rewrites a domain decorator as a base class. It moves the options of a decorator or a `register()` call to the class statement. When it moves `abstract=True` from a `register(Order, abstract=True)` call, it deletes the call. It lists a decorator or call that passes `internal`, `auto_generated` or `framework`, and leaves it unchanged. It also lists and leaves an abstract class that another call registers with no options, when the rewritten class would raise. It deletes the `register()` calls that a domain's folder makes redundant. It keeps them for a domain that a module calls `init(traverse=False)` on, or passes to a module-level project function that makes this call on the parameter, when the source shows which domain and function the call names.                                                                                                                                                                                                                         | Change by hand each [form that the command leaves](https://docs.proteanhq.com/dev/reference/cli/upgrade/#forms-the-rewrite-leaves-unchanged). Restore the deleted `register()` calls of a domain when the command [does not trace](https://docs.proteanhq.com/dev/reference/cli/upgrade/#where-each-class-gets-its-domain) its `init(traverse=False)` call.                                                                                                                                                                                                                            |
| **`protean upgrade` rewrites field functions**                                     | `protean upgrade <path>` rewrites a field function in a class body as an annotation, with `field()`, `auto()` or `timestamp()` where needed. It leaves some calls unchanged, such as `Auto(increment=True)`. It also leaves a call with a length, bound, text option or `choices` that the new annotation refuses, such as `Integer(max_length=5)` or `List(choices=["a"])`. On `Status` and on a field with an Enum in `choices`, it drops `max_length`, `min_length` and `sanitize` and reports the drop. `protean upgrade --check <path>` reports each field function as `OLD_FIELD_FUNCTION`, `INCREMENT_REMOVED` or `IDENTIFIER_NEEDS_MAX_LENGTH`. It reports a call that is or holds a `ValueObjectFromEntity` as `OLD_VALUE_OBJECT_FROM_ENTITY`. A `ValueObject`, `HasMany` or `HasOne` becomes an annotation that names the class. A `Reference` to another aggregate becomes a field that holds the identifier. A `Custom` field becomes [`field(converter=..., serializer=...)`](#custom-becomes-fieldconverter-serializer). | Change by hand each [field call that the command leaves](https://docs.proteanhq.com/dev/reference/cli/upgrade/#field-declarations). Review the [behaviour findings](https://docs.proteanhq.com/dev/reference/cli/upgrade/#output) after a rewrite. Replace each use of a removed [`Reference` attribute](https://docs.proteanhq.com/dev/reference/cli/upgrade/#references-to-another-aggregate) with the new field. Add `field(max_length=...)` to keep a length limit. The stored column keeps its 255-character bound until a migration widens it.                                   |
| **`protean upgrade` moves stored names to database models**                        | `protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function from an element to its database models. `protean upgrade --check <path>` reports `OLD_REFERENCED_AS`, `OLD_ELEMENT_SCHEMA_NAME` and `OLD_ELEMENT_RAW_INDEX` for them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | [Check the result](#check-the-result) after a rewrite.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`protean upgrade` rewrites child methods and value objects made from an entity** | `protean upgrade <path>` rewrites calls of `add_<field>`, `remove_<field>`, `get_one_from_<field>` and `filter_<field>` as list code. It writes the value object class that `ValueObjectFromEntity` or `value_object_from_entity()` built from an entity. `protean upgrade --check <path>` reports these uses as `OLD_CHILD_METHOD` and `OLD_VALUE_OBJECT_FROM_ENTITY`. After the rewrite, removing a child that the list does not hold raises `ValueError`. A lookup returns the first of several matches. A written class raises `ValidationError` for a value outside the entity's limits.                                                                                                                                                                                                                                                                                                                                                                                                                                          | Review the [behaviour findings](https://docs.proteanhq.com/dev/reference/cli/upgrade/#output) after a rewrite. Change by hand each [child method call](https://docs.proteanhq.com/dev/reference/cli/upgrade/#child-method-calls-left-unchanged) and each [value object use](https://docs.proteanhq.com/dev/reference/cli/upgrade/#value-objects-made-from-an-entity-left-unchanged) that the command leaves.                                                                                                                                                                           |
| **`protean new --from-model` drops the `text` and `identifier` types**             | A model file that declares a field as `text` or `identifier` makes `protean new --from-model` fail with an error that names the replacement. In `protean.scaffold`, `emit_model` raises `ModelEmitError` on an IR field of kind `text` or `identifier`, and `generate_slice_plan` raises `SliceGeneratorError` on a field of type `Text` or `Identifier`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Write `string` in place of `text` and `identifier`. Write `string(key)` for the key field of a projection ([Building from a model](https://docs.proteanhq.com/dev/reference/cli/project/new/#building-from-a-model)).                                                                                                                                                                                                                                                                                                                                                                  |

### Domain model

| What changed                                                                         | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Email port removed**                                                               | `@domain.email`, `Domain.send_email()`, `BaseEmail`, the email providers and the `sendgrid` extra are gone, and code that uses them raises `AttributeError` or `ImportError`. Protean ignores an `[email_providers]` block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Send email from an event handler or subscriber that calls your own notification service. Delete `[email_providers]` blocks, including those in environment sections.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **APIs deprecated for removal in 0.19.0 are removed**                                | Code that uses an API 0.18 scheduled for removal in 0.19.0 raises `ConfigurationError`, `ImportError`, `AttributeError` or `TypeError`. These are `is_event_sourced=`, `published` on a command, `Method`, `Nested`, `pickled=` on `List` and `protean.utils.*` shims.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Use `event_sourced=` in place of `is_event_sourced=`. Remove `published` on commands, `Method`, `Nested`, `pickled=` on `List` and the `protean.utils.*` shim imports.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **State-based aggregates save their events only through `add()`**                    | Events raised on a state-based aggregate that was only read are not saved at commit, with no log and no error. Events raised on an aggregate before its removal with `_dao.delete()` are not saved either. Tests that expect such an event in the event store or the outbox fail.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Call `repository.add()` on the aggregate after its last change, and again after any later change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A cache refuses a projection whose identifier is `None`**                          | `Cache.add()` and `Cache.remove()` raise `IncorrectUsageError` for a projection whose identifier is `None`, such as one declared `Auto(identifier=True, default=None)`. In 0.18, every such projection of one class shared one cache entry.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Pass the identifier when you create the projection. Or remove `default=None` from an `Auto` or `Identifier` field, so that Protean generates the identifier.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A cache-backed projection rejects a database model**                               | A database model for a cache-backed projection raises `IncorrectUsageError`. Registration raises when the model names the projection as a class and the projection already has its cache. `domain.init()` raises in every other case.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Delete the model. To keep its table name or columns, store the projection in a database instead of a cache.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **An event-sourced aggregate cannot declare a unique field**                         | A `unique=True` field on an event-sourced aggregate or one of its entities raises `IncorrectUsageError`. Registration raises for a field on the aggregate, and `domain.init()` raises for a field on an entity. The identifier is exempt.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Remove `unique=True` from the field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **An event-sourced aggregate cannot declare a unique index**                         | An `Index(..., unique=True)` on an event-sourced aggregate or one of its entities makes `domain.init()` raise `IncorrectUsageError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Remove `unique=True` from the index. A non-unique `Index` still passes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Two query handlers for one query raise at `domain.init()`**                        | Two query-handler classes that read one query make `domain.init()` raise `IncorrectUsageError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Keep one handler per query. Merge the logic into one `@read` method on one handler class, or delete the handler you do not need.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A retried `domain.init()` raises the first error again**                           | A second call to `domain.init()` after a failed one raises the same error as the first. `init()` rebuilds the handler maps of every command handler, projector, query handler and process manager.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Fix the handler that the error names, then call `init()` again.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **An unused `identity_function` raises at `domain.init()`**                          | A domain with an `identity_function` and the default `identity_strategy`, `uuid`, makes `domain.init()` raise `ConfigurationError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Set `identity_strategy = "function"` in `domain.toml` to use the function. On the `string` identity type, `domain.init()` then raises for each concrete aggregate, entity or database-backed projection that relies on the added `id`. Declare `id: str = field(identifier=True, max_length=N, default_factory=...)` on each one, as in [A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length). Remove `identity_function` from `Domain(...)` to keep UUIDs.                                                                                                                                                                                                                                            |
| **A configuration section that is not a table raises `ConfigurationError`**          | Loading the domain's configuration raises `ConfigurationError` when `tool` or `tool.protean` in `pyproject.toml`, or the section that `PROTEAN_ENV` names, holds a value that is not a table. The message names the section.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Write the section as a table, such as `[tool.protean]`, or point `PROTEAN_ENV` at a section that is a table.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A string reference that names two registered elements raises the ambiguous code**  | A string reference such as `HasMany("Line")` that matches two registered elements makes `domain.init()` raise `ConfigurationError` with code `CONFIG_AMBIGUOUS_ELEMENT_NAME`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Name the class by its fully qualified name, as in `HasMany("shop.billing.Line")`, or rename one class. Check `exc.code` where code matched the `Unresolved references` text.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **An annotation that names an undefined class raises at `domain.init()`**            | `domain.init()` raises `ConfigurationError` when a quoted field annotation on an aggregate, entity, event, command, query, projection or process manager names a class that does not exist.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Correct the name, or define the value object it names in the element's module or register it with the domain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A child's `Reference` to its parent must carry the parent's name and link**        | `domain.init()` raises `IncorrectUsageError` when a child under `HasOne` or `HasMany` declares a `Reference` to its parent under another name or with another link, or another kind of field under the parent's name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Rename the `Reference` to the parent's name, such as `post`, with the link the parent reads. Keep `referenced_as` when the `HasMany` or `HasOne` field names that link with `via`. Rename a field of another kind that uses the parent's name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **A `HasMany` field records changes to its list**                                    | Assigning a list to a `HasMany` field replaces the children. 0.18 added the assigned children to the current ones. `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` on the list add and remove stored children, and run the invariants. 0.18 changed the list in memory and saved nothing. `insert`, `sort`, `reverse`, `*=`, `items[i] = x` and a slice assignment raise `NotSupportedError`. `append`, `extend` and `+=` raise `IncorrectUsageError` for a child that the list holds. Those three and an assignment raise it for another object with the identity of a held child, and for a child given twice. `add_<field>()` and `remove_<field>()` change the list in place, where 0.18 built a new list. A loop over `order.items` that calls `order.remove_items(item)` therefore skips children and raises no error. During replay, a name in `reserved`, such as `self.items`, now returns a stand-in. `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` on it do nothing, and code that reads it, such as a loop or `or`, raises `AttributeError`. `hasattr(self, "items")` is now true there.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | To keep the current children, call `append`, `extend` or `add_<field>()` in place of the assignment. Replace `insert` and `items[i] = x` with `append`, after a `remove` where the new child takes the place of an old one. Replace `sort` and `reverse` with `sorted(order.items, key=...)` where you read the list. Change a current child in place, and do not assign a copy of it. To edit a list without changing the aggregate, copy it with `list(order.items)`. Loop over `list(order.items)` when the loop adds or removes children. In an `@apply` method of an old event, delete a guard such as `getattr(self, "items", None) or []` or `hasattr(self, "items")`, and delete the code that reads the removed list. |
| **A child entity's invariants run once an aggregate holds it**                       | Until an entity first joins an aggregate, building or changing it runs its field checks and `Status` transitions only. Its `@invariant.pre` and `@invariant.post` methods no longer run in that time. The `post` methods first run when the entity joins, through the constructor, an `add_<field>()` call, a list call or an assignment. The `pre` methods first run before the next change to that aggregate. The `ValidationError` has the aggregate's class as `location`, and each message keeps the key the invariant raises, such as `code` or `_entity`. A failed `badge={...}` invariant is therefore keyed `code` in place of `badge.code`. `from_dict` runs the invariants of an aggregate and its entities only after every nested entity builds and every value of the aggregate passes its field check. The `min_length`, `max_length` and `validators` rules of the aggregate's own child entity fields run with the invariants, and one error holds both failures. In create mode, an omitted required child entity field is reported with failed field checks too. A nested value object runs its own invariants when `from_dict` builds it. An entity that never joined an aggregate also runs none when its own repository loads or saves it. That repository can store a value that breaks an invariant, and loading the aggregate then raises `ValidationError`. An entity that has not joined an aggregate runs the `required`, length and `validators` rules of its `HasMany` and `HasOne` fields on each `add_<field>()` and `remove_<field>()` call. An `@apply` method that calls `add_<field>()` on a new entity runs them in replay too, so a stored event that breaks a rule tightened later raises `ValidationError`. | Add the entity to its aggregate in a test that expects an invariant to raise. Move an `except ValidationError` from the entity's constructor to the call that adds the entity. Read the key the invariant raises in `messages`. Change an entity through its aggregate in place of its own repository. Keep a rule on a child's `HasMany` or `HasOne` field wide enough for the stored events, or move the rule to an `@invariant.post` method.                                                                                                                                                                                                                                                                                |
| **`from_value_object()` generates a child's identifier**                             | `from_value_object()` generates the identifier of a nested child entity when the value object holds `None` for it and the identifier has a default, such as the added `id`. 0.18 raised `ValidationError`. It also fills the child's `timestamp()` fields that hold `None`, unless the aggregate is event-sourced. An identifier with no default, such as `String(identifier=True)`, still raises `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Change a test or an `except ValidationError` that expects the error for a child with no identifier. To refuse such a child, check its identifier before you call `from_value_object()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A removed child keeps its own children**                                           | A child removed from a `HasMany` field, or a `HasOne` field set to `None`, keeps its own `HasMany` and `HasOne` fields. A child moved to another field of its parent keeps its children in memory and in storage.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Clear a removed child's fields in your own code where you expected them empty.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **A child moved to an occupied `HasOne` field replaces the child there**             | Moving a stored child from one field of an aggregate or entity to a `HasOne` field that holds another child stores the moved child. The same save deletes the replaced child and the entities enclosed in it. In 0.18, the result depended on the order in which the class declares the two fields. With the `HasOne` field that receives the child declared first, the save deleted the moved child and kept the replaced one, without an error. With the field that the child left declared first, the save raised `ObjectNotFoundError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Remove code that worked around the lost child or the error, such as a second save that adds the child again, or an `except ObjectNotFoundError`. To keep the replaced child, assign it to another field before the save.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A child saved under another parent stays stored**                                  | A stored child taken out of one parent and assigned to a `HasOne` field of another parent stays stored when the new parent is saved first, the child has no edit after that save, and the child no longer holds its link to the old parent. The [relationships guide](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent) lists the moves that leave the old link in place. In 0.18, the later save of the old parent deleted the child without an error, and the new parent lost it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Save the new parent before the old one. Where you relied on the old parent's save to delete the child, set the new parent's field to `None` and save the new parent.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A new `HasOne` object with the stored identity replaces the stored child**         | Assigning a new object such as `Note(id=order.note.id, text="n2")` to a `HasOne` field, directly or after `None`, now stores the values of the new object. The save deletes the stored child and the entities enclosed in it. It raises `ValidationError` when an invariant fails without those entities. In 0.18, the save after a direct assignment kept the row of the stored child and dropped the new values of its plain fields without an error. An entity passed in a `HasMany` field of the new object was stored beside the enclosed ones. An entity passed in a `HasOne` field replaced the enclosed one, and `None` passed there deleted it. The save after `None` and the new object raised `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | To keep the enclosed entities, change the fields of the stored child in place, as in `order.note.text = "n2"`, or pass those entities when you build the new object.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A new `HasMany` object with a removed child's identity replaces the stored child** | Removing a stored child from a `HasMany` field and adding a new object with its identity, such as `Line(id=line.id, name="new")`, deletes the entities enclosed in the stored child. The save stores the new object with the entities you gave it, also when one of them carries the identity of an enclosed entity. In 0.18, the save kept the enclosed entities. An entity with a stored identity that you added to the new object with `add_<field>()`, or assigned to its `HasOne` field, was dropped without an error, and one passed in a `HasMany` field of its constructor raised `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | To keep the enclosed entities, change the fields of the stored child in place, or give those entities to the new object.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Abstract events and commands cannot be created**                                   | Creating an event or command registered with `abstract=True` raises `NotSupportedError`. Reading a stored event of a class with `abstract=True` and `part_of` raises `DeserializationError`, and an event-sourced aggregate with one in its stream fails to load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Declare a concrete subclass that belongs to an aggregate, and create that. To keep stored events readable, remove `abstract=True` from a class that has `part_of`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **An inner `class Meta:` raises `ConfigurationError`**                               | An element class that declares an inner `class Meta:` raises `ConfigurationError`. The check runs on a decorated class, a class statement and a subclass of `ElasticsearchModel`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Move each option to a class keyword, as in `class Ledger(Aggregate, limit=50):`. An Elasticsearch model keeps its inner `class Index:`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`domain.init()` registers each class in the domain's folder**                      | `domain.init()` imports modules at every depth of the domain's folder and registers each element class in it, with or without a decorator. Two domains on one folder, unregistered classes and test folders under the domain file can now raise. A base class in the folder registers as an element of its own, such as the `<Name>Base` class that `protean add` wrote to `aggregate_base.py`. `init()` skips a folder whose name starts with a dot, a symlinked folder, a folder that holds `pyvenv.cfg` and a migrations folder. A class that registered only because `init()` imported such a folder no longer registers.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Give each domain its own folder, declare shared base classes with `abstract=True`, and register classes before `init()`. Add `abstract=True` by hand to each existing `<Name>Base` class that `protean add` wrote. Move a module from a skipped folder into a folder that `init()` imports, or import it where the domain runs. See [Register elements](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#by-folder).                                                                                                                                                                                                                                                                                  |
| **A class belongs to one live domain at a time**                                     | When a second domain registers a class that a live domain holds, the decorators, `register()` and `init()` raise `IncorrectUsageError`. `register_external_event()` raises it when its type string differs from the one the holding domain sets.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Call `close()` on each domain when its test ends. Map an event your domain registers only under the domain's own type string. See [One live domain per class](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#one-live-domain-per-class).                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **One type string names one class in a domain**                                      | `register_external_event()` raises `IncorrectUsageError` when the domain mapped another class under its type string, or when the string is any version of the type string of an event or command the domain holds or of a fact event or transition event it generates. `domain.init()` raises it when the domain mapped another class under any version of the type string of a held or generated class. In 0.18 the class written last took the string in the domain's type map with no error, and `init()` wrote the classes the domain holds. A message carrying the string loaded as that class, and a handler of the other class received it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Map an external event under a type string whose domain and class name match no event or command of your domain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **mypy with the plugin checks class keywords on Pydantic kinds**                     | With `protean.ext.mypy_plugin` enabled, mypy reports a misspelt class keyword on an aggregate, entity, value object, command, event, query, projection or process manager as `[call-arg]`, and a value of the wrong type as `[arg-type]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Fix the keyword the error names. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#class-keywords) lists the keywords the plugin leaves unchecked.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **mypy with the plugin reports `id=` beside a declared identifier**                  | With `protean.ext.mypy_plugin` enabled, mypy changes two results for an aggregate or entity whose own class body declares `pid: str = Identifier(identifier=True)` or `pid: Identifier(identifier=True)`. The `.id` of the element has the type `Any`, both on a class registered with a decorator and on a class that extends its Protean base. In 0.18 it had the type `str` on both. mypy also reports `id=` as `[call-arg]` on a class registered with a decorator. In 0.18 it reported that argument only on a class that extends its Protean base.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Remove the `id=` argument, which raises `ValidationError` at runtime. Read the declared identifier, such as `order.pid`, in place of `order.id`. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#known-limitations) lists the identifiers the plugin does not detect.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **pyright and mypy report a call that leaves out a required field**                  | For a class that extends a Protean base, pyright and mypy, with or without `protean.ext.mypy_plugin`, can report a constructor call that leaves out an annotated `field()` call with none of `default`, `default_factory` and `init=False`. With the plugin, mypy can also report a call that leaves out a public name annotated with a Python type and given no value, such as `name: str`. Both checkers report a call that passes a field declared with `field(init=False)`. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#element-members) states which keywords a subclass must pass.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Pass the required field in the call, or give the field a default. Remove the argument for a field declared with `init=False`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **pyright and mypy check the arguments of `field()` against the annotation**         | pyright and mypy, with or without `protean.ext.mypy_plugin`, report a `default` or a `default_factory` whose value does not match the field's annotation, such as `code: str = field(default=1)`. In a call with neither argument, they report a `choices` list whose items do not match, such as `size: str = field(choices=[1, 2])`. They do not check these three arguments in a call that passes `transitions`. They also report an unknown key in the `error_messages` of `field()` and `timestamp()`, and a variable of type `dict[str, str]` passed as `error_messages` to either. pyright reports the same two errors in `auto()`. For a field with a `converter`, pyright takes the type of the constructor keyword from the converter's parameter, and mypy takes it from the annotation.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Write each value in the annotated type, such as `price: Decimal = field(default=Decimal("0"))`. Annotate a field that has `default=None` with an optional type, such as \`str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **mypy with the plugin applies `auto_add_id_field=False` to a decorated class**      | With `protean.ext.mypy_plugin` enabled, the `.id` of some aggregates and entities has the type `Any`. This happens on a class that has a decorator, extends its Protean base and passes `auto_add_id_field=False` or `abstract=True` in its class statement. In 0.18 it had the type `str`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | On a class with `auto_add_id_field=False`, remove each read of `.id`, because the class has no `id` field at runtime. If the class declares an identifier, read that field. On a class with `abstract=True`, keep a read of `self.id` in a method when each concrete subclass has an `id`. If mypy then reports `[no-any-return]`, convert the value, such as `str(self.id)` for a string identity.                                                                                                                                                                                                                                                                                                                            |
| **A `@model_validator` on a domain class raises**                                    | An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a Pydantic `@model_validator`, in any mode, raises `IncorrectUsageError` when Python creates the class. The message names the class and the validator.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | On an aggregate, an entity or a value object, state a rule across fields as an [`@invariant`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md). For any other kind, check the rule in the aggregate or the handler. Reshape input in a factory method before you construct the object.                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A `@computed_field` on a domain class raises**                                     | An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a method with Pydantic's `@computed_field` raises `IncorrectUsageError` when Python creates the class. In 0.18, `to_dict()`, message payloads and stored rows left such a value out.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Replace the decorator as [Replace `@computed_field` with `@computed`](#replace-computed_field-with-computed) shows.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A `model_config` that weakens Protean's checks raises**                            | A domain class raises `IncorrectUsageError` when Python creates it, if its `model_config` differs from `extra="forbid"` or `validate_default=True`. An aggregate, entity, projection or process manager also raises if its `model_config` differs from `validate_assignment=True`. A setting that the class inherits counts. The exception is a plain Python class that you pass to a domain decorator or `register()`: a setting on one of its bases has no effect. In 0.18, `extra="allow"` kept undeclared fields on the object.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Remove the setting. Declare a field for each value the class holds, or hold free-form data in a `dict[str, Any]` field. If the class set `validate_default=False`, correct each `default_factory` that returns a value its field refuses. If it set `validate_assignment=False`, correct each assignment that now raises `ValidationError`. Then [correct the stored data](#correct-the-stored-data), because a load refuses a stored value that breaks a field check.                                                                                                                                                                                                                                                         |
| **Pydantic field validators and other `model_config` settings are deprecated**       | A domain class that declares a Pydantic `@field_validator` or `@validator` emits `RemovedInProtean021Warning` when Python creates it. So does a domain class whose `model_config` differs from the one Protean sets in any other way. The warning names the class, each validator and each setting. A subclass of a Protean class also warns for a validator from a mixin and for an inherited setting. It gives no warning for a validator that it only inherits from another domain class. On a plain Python class that you pass to a domain decorator or `register()`, a validator or setting from one of its bases has no effect and gives no warning. The validators and settings work until 0.21.0, when such a class raises. The exception is `_create_new()`, which [refuses some of them](#_create_new-refuses-pydantic-hooks-on-the-identifier) from 0.19.0.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Check one value with [`field(validators=[...])`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators). State a rule across fields as an `@invariant` on an aggregate, an entity or a value object. Normalize a value, such as to lower case, in a factory method before you construct the object.                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Commands, events, queries and projections reject `@invariant` methods**            | A command, event, query or projection that defines or inherits an `@invariant.pre` or `@invariant.post` method raises `IncorrectUsageError` when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Move a single-field rule into a field constraint, such as `Integer(min_value=1)`, or `validators=[...]`. Move a rule across fields into the handler, aggregate, query handler or projector that acts on the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`atomic_change` checks the status fields of child entities**                       | On exit, `atomic_change` raises `ValidationError` for an illegal `Status` move on a child entity and restores the aggregate and its children. `@apply` handlers and aggregate enrichers run inside such a block, so they raise too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Check each child status assignment in `@apply` handlers and aggregate enrichers against the field's `transitions` map. Run a lone assignment outside a block to get the error at once.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Projections require their required value objects**                                 | A projection created without a `ValueObject` field declared `required=True` raises `ValidationError` keyed on the field name. A column name such as `price_amount` raises `ValidationError`, as [A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object) describes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Pass the value object when the projector constructs the projection. When the value is not known at construction, drop `required=True` from the field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A projection with two identifier fields raises**                                   | A non-abstract projection with more than one `identifier=True` field raises `NotSupportedError` when Protean creates the class or the domain registers it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Declare one identifier field built from both values, such as `json.dumps([customer_id, product_id])`. Keep the two values as plain fields to filter on them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A field named `id` must be the identifier**                                        | An aggregate, entity or projection that declares a field named `id` without `identifier=True` raises `IncorrectUsageError` when Protean creates or registers the class. The rule covers a field class, an annotation, `field()` and `auto_add_id_field=False`. Commands and events are exempt. A projection with no identifier field gets the added `id` field, the same as an aggregate. A concrete projection that declares its own identifier and subclasses a base projection with no identifier has two identifier fields and raises `NotSupportedError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Mark `id` with `identifier=True` when it holds the identity, or rename the field, such as to `legacy_id`. Declare a base projection with the class keyword, as in `class Base(Projection, abstract=True):`, or declare the identifier on the base. Registering a `Projection` subclass with `abstract=True` leaves the added `id` on it.                                                                                                                                                                                                                                                                                                                                                                                       |
| **A process manager no longer gets an `id` field**                                   | A process manager has no `id` field, and passing `auto_add_id_field` raises `ConfigurationError`. Two constructed instances with no correlation value are unequal. `protean ir check` reports a committed IR as stale for a domain with a process manager.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Read the correlation field, such as `pm.order_id`, in place of `pm.id`, and remove `auto_add_id_field`. An instance started before 0.19 saved its correlation value under `id`, and Protean does not rerun its start handler. If that handler did not assign `order_id`, `pm.order_id` is `None` after the upgrade: declare `id = Identifier(identifier=True)` and keep reading `pm.id` until every such instance has completed. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                              |
| **Construction takes keyword arguments only**                                        | Passing a positional argument of any type to an aggregate, entity, value object, command, event, query, projection, process manager or `DAO.create()` raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Merge dicts with \`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Invariant errors carry a plain `dict`**                                            | A `ValidationError` from an invariant on an existing entity or aggregate carries `messages` as a plain `dict`. Reading an absent key raises `KeyError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Read a key that may be absent with `e.messages.get(key, [])`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`process(..., asynchronous=True)` inside a Unit of Work waits for the commit**     | In a `command_processing = "sync"` domain, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None` and runs the command after the commit. A failure in that command raises `TransactionError` from the caller's `commit()`. In a process manager, the transition stays saved when the command fails, and the `TransactionError` stops the remaining handler methods for that event. A command that Protean handles itself is stored with `asynchronous` set to `False` in its metadata.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Remove code that reads the return value inside a Unit of Work. Read the command's changes after the commit, or call `process` without `asynchronous=True`. Catch the command's error as `TransactionError` from `commit()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **An empty `HasOne` field of an event-sourced aggregate reads `None`**               | On an event-sourced aggregate or one of its entities, a `HasOne` field with no child reads `None` in place of `[]`, the same as on an aggregate that is not event-sourced. A `HasMany` field with no children still reads `[]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Test the field with `is None` in place of a comparison with `[]` or a list method. A truth test such as `if order.shipment:` needs no change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **An event-sourced aggregate refuses a field change outside `@apply`**               | Assigning or deleting a field of an event-sourced aggregate or one of its entities outside an `@apply` method raises `IncorrectUsageError`. So does an in-place change to a list, dict or set field, such as `append()`, and `model_copy(update=...)`. An `add_<field>()` or `remove_<field>()` call outside an `@apply` method raises it too. So does a call that adds or removes a child through a `HasMany` list, such as `self.items.append(item)`, and so does linking a child under a parent outside the aggregate that holds it or has removed it. 0.18 accepted the change, and the repository did not save it, because it stores only the aggregate's events. An identifier reassignment, a frozen-field write or an illegal status move outside `@apply` now raises `IncorrectUsageError` in place of `InvalidOperationError` or `ValidationError`. A method that sets a field and then raises an event whose `@apply` method sets the same field raises at the assignment. `protean check` reports the writes it can match in a method body as `ES_STATE_CHANGED_OUTSIDE_APPLY`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Delete the assignment when the event's `@apply` method sets the field. Otherwise raise an event and change the field in its `@apply` method. In a test, build the state by raising events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A handler with no method for a command or query raises `IncorrectUsageError`**     | A direct call to `_handle` on a command handler or query handler with no method for the message raises `IncorrectUsageError`. `domain.process` and the server are not affected.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Catch `IncorrectUsageError` in place of `StopIteration` around a direct `_handle` call.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`can_transition_to()` raises for an unknown field**                                | `can_transition_to()` raises `IncorrectUsageError` for a field name the class does not have, such as a misspelled name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Pass the name of a field of the class. For a `Reference` or `ValueObject` field, pass the field's own name, such as `order` or `address`, in place of `order_id` or `address_city`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`defaults()` removed**                                                             | Protean no longer calls a `defaults()` method on an aggregate, entity, value object or projection, so the field it filled keeps its declared default, usually `None`. A `super().defaults()` call raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Move the computation into a factory classmethod named after the domain action, such as `Invoice.issue()`, that returns `cls(...)`. Test the optional argument with `is None`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A subclass replaces an inherited invariant only with an `@invariant` method**      | A plain method with the name of an inherited invariant raises `IncorrectUsageError` when Protean registers the class. An `@invariant` method of that name now replaces the parent's rule.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Rename the subclass method to keep the parent's rule. Mark it with `@invariant.pre` or `@invariant.post` to replace the rule. In a value object, use `@invariant.post`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Two `$any` methods on one event handler raise at `domain.init()`**                 | An event handler with more than one `@handle("$any")` method, inherited methods included, raises `IncorrectUsageError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Merge the logic into one `@handle("$any")` method.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`init()` leaves out the classes of an earlier load of a file**                     | After a module of a domain is reloaded in one process, `init()` leaves out the earlier classes and emits a `RuntimeWarning`. It raises `IncorrectUsageError` when the domain or a module that was not reloaded still refers to an earlier class. It also raises when a module in the domain's folder that was not reloaded holds the closed earlier domain. It raises when such a module holds a module from the earlier load that holds an earlier class or the closed earlier domain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Close the domain, then reload each of its modules, the module that creates the domain included, or restart the process. See the [registration guide](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#reloading-a-domains-modules).                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **`init()` leaves out a class whose class statement raised**                         | `init()` registers only the classes whose class statement finished, so the first error of a class statement is no longer hidden by a second one from `init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | None. Code that forced a garbage collection or kept the class outside the domain folder to avoid the second error can drop that step.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **An aggregate or entity that names a replaced entity raises at `domain.init()`**    | When a later entity of the same name replaces an entity class, `domain.init()` raises one `ConfigurationError` that lists each field, field annotation or option of an aggregate or entity that holds the replaced entity. `Domain.check()` raises the same error. A reference to a replaced class of another element type keeps the replaced class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Delete the earlier class statement, or declare the class that names it after the later class. A string reference such as `HasMany("LineItem")` names the class the registry holds.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **Events and commands compare by id and payload**                                    | Two events or commands compare equal only with the same class, message id and payload, so `PlaceOrder(order_id="1") == PlaceOrder(order_id="2")` is `False`. `hash()` raises on a payload JSON cannot encode.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Compare `_metadata.headers.id` to match messages by id alone.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A command's message id is a UUID4**                                                | Each command gets a UUID4 message id in `metadata.headers.id`. An event's `causation_id`, the span attribute `protean.command.id` and the CloudEvents `id` carry that UUID4.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Read the aggregate identifier from the command's identity field, such as `command.order_id`, or from `metadata.headers.stream`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`part_of` must name the right kind of element**                                    | An element whose `part_of` names the wrong kind of element as a class raises `IncorrectUsageError` when it registers. A `part_of` string that names the wrong kind registers, and `domain.init()` raises `ConfigurationError` that reports the reference as unresolved and lists no accepted kinds. An entity tied to an abstract aggregate raises too, and an entity chain that loops back on itself fails `domain.init()` with `ConfigurationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Point `part_of` at a kind of element the element accepts. The `IncorrectUsageError` message names the kinds it accepts. Check a `part_of` string against the same kinds.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A sync handler runs with its event as the current message**                        | Under `event_processing = "sync"`, each event handler, process manager and projector runs with the event it handles as `g.message_in_context`. An event or command that the handler raises or dispatches stores the handled event's `headers.id` as its `causation_id` and the event's `correlation_id`. In 0.18 such a message took its IDs from the command that raised the event. For an event raised in an application service or a plain unit of work, it stored no `causation_id` and started a new `correlation_id`. A command that a sync handler dispatches takes the event's stream as its `origin_stream` and no longer inherits the root command's deadline. An event that a sync handler raises no longer inherits the command's `origin_stream`. A version-conflict retry of a sync handler no longer stops at the root command's deadline. A failed invariant or a domain exception in a sync handler run outside a command now logs to `protean.security`. Async processing behaves the same way.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Update queries and tests that expect the 0.18 sync causation chain. The chain now matches async processing. [ADR-0053](https://docs.proteanhq.com/dev/adr/0053-run-each-sync-event-handler-under-its-event/index.md) records the rule.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **List, dict and set values of value objects and messages refuse in-place changes**  | On a value object, an event, a command or a query, an in-place change to a list, dict or set field value raises `IncorrectUsageError`. The change can be a method call such as `swatch.colors.append("blue")`, an item assignment such as `settings.prefs["k"] = 1`, or an augmented assignment such as `+=`. Assigning a field of an event, a command or a query built with `model_construct()` raises it too. A list, dict or set nested in lists and dicts inside the value refuses changes too. A tuple or an `OrderedDict` in an untyped `List()` field is [stored as it is](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes). The message is the one that assignment to the field raises, such as "Value Objects are immutable and cannot be modified once created". `type(swatch.colors) is list` returns `False`, because the field holds a subclass of `list`, `dict` or `set`. A field of an aggregate, entity or projection that is assigned such a value holds its own copy of these lists, dicts and sets, and the copy accepts changes. A process manager field assigned such a value accepts changes to the outer list, dict or set. On that field, a change to a list, dict or set nested where the field's type says `Any`, as in `list[Any]`, `dict[str, Any]` or an untyped `List()` or `Dict()`, raises `IncorrectUsageError`. A `heapq` function and a call such as `list.append(swatch.colors, "blue")` still change the value. A serializer that selects by exact type rejects the value, so `yaml.safe_dump(swatch.colors)` raises `RepresenterError`.                                                                                                                                   | Build the new value and create a new element with it. On a value object, call `replace()`, as in `swatch.replace(colors=[*swatch.colors, "blue"])`. To change a copy, call `list()`, `dict()`, `set()` or `copy.copy()` on the value. A shallow copy keeps the nested values read-only, and `copy.deepcopy()` copies every level. Use `isinstance()` in place of `type(...) is list`, `type(...) is dict` or `type(...) is set` checks on these values. Pass `to_dict()` output, or a `copy.deepcopy()` of the value, to a serializer that selects by exact type.                                                                                                                                                              |

### Fields

| What changed                                                                                            | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **A `bytes` field reads text as base64, and `to_dict()` writes JSON forms**                             | A `bytes` field reads a `str` as strict standard base64 and raises `ValidationError` on text that is not valid base64. `to_dict()` and message payloads write `time`, `timedelta` and `bytes` values as text and a `set` as a list.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Pass `bytes`, such as `"hello".encode()`, or base64 text to a `bytes` field. Read `to_dict()` output in the [JSON forms](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms), or pass the dict to the element's [`from_dict` with `rebuild=True`](#a-load-checks-every-stored-value).                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Choices must match the field's type**                                                                 | A field whose choices mix types, include `None`, or hold a subclass of the field's type raises `IncorrectUsageError` when Protean creates the class. `choices` on a `List()` or a `Dict()` field raises too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Give each choice the field's type, as in `Float(choices=[1.0, 0.5])`. Leave `None` out of an optional field's choices. For an Enum over integer values, annotate the field with the Enum or use `Integer(choices=Priority)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A field with `choices` reads text as the field without them does**                                    | A `time`, `date`, `timedelta`, `Decimal`, `int`, `float`, `bool` or `IntEnum` field, or a field over another Enum that subclasses `int`, with `choices` accepts the text of a choice, such as `"2.0"` for `Decimal("2.00")`, and holds the choice. In 0.18, such text raised `ValidationError`. Fact events and `value_object_from_entity()` classes read the text of a choice too. A list item, a set item and a dict value with `choices` read text by the same rule. A `List()` whose `content_type` is a field function with `choices`, such as `List(content_type=Date(choices=[...]))`, follows it too. On a model with `strict=True`, a field or an item of any of these types except `time` still refuses text. A `Status` field and a `List()` of `Status` items over integer or date values still refuse text.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Change each test or caller that expects `ValidationError` for the text of a choice. To refuse text, check the type before you pass the value. See [`choices`](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`List` and `Dict` enforce `max_length` and `min_length`**                                             | A `List` or `Dict` field raises `ValidationError` on create and on update for a value outside its `max_length` or `min_length`. A bound that is not an `int` of zero or more, or a `min_length` above `max_length`, raises `IncorrectUsageError` when Protean creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Raise the bound to the largest count the field must hold, or remove the keyword. Give each bound a whole number of zero or more.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **An identifier declared with `field()` follows the identifier rules**                                  | `field(identifier=True)` raises `IncorrectUsageError` when Protean creates the class for an annotation other than `str`, `int` or `uuid.UUID`, an annotation that accepts `None`, or a `default`. Protean no longer generates its value: constructing the object without it raises `ValidationError`, such as `{'ref': ['is required']}`, and so does `_create_new()`. `auto()`, `Identifier(identifier=True)` and the added `id` still generate a value. `String(identifier=True)` still gets a generated value from `_create_new()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Annotate the identifier as `str`, `int` or `uuid.UUID` with no `None`, and remove the `default`. Pass the value, or give the field a `default_factory` that returns a new identity.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`_create_new()` refuses Pydantic hooks on the identifier**                                            | `_create_new()` raises `IncorrectUsageError` on an aggregate with a Pydantic `@field_validator` or `@validator` that names the identifier or `"*"`, or with a `model_config` that differs from the one Protean sets. A validator or a `model_config` inherited from a base class counts. An aggregate that a domain decorator builds from a Pydantic `BaseModel` class follows the same rule. In 0.18, `_create_new()` skipped both, so it could set an identity that the constructor refuses or changes. The constructor and `from_events()` behave as before.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Remove the setting and every such validator. To check the identity, declare the identifier with `field(validators=[...])`, or with `auto(identifier=True, validators=[...])` if Protean generates it. To change it, such as to lower case, normalize it in the factory method before you pass it to `_create_new()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Surrogate `Auto` fields read the identity settings**                                                  | An `Auto()` field without `identifier=True` generates its value from its own identity arguments and the domain's `identity_strategy`, `identity_function` and `identity_type`. The default domain still generates UUID text. A custom strategy, function or type can give another value.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Check code and stored data that depend on the UUID form. Pass an explicit surrogate key when an existing record must keep its value.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **A plain type annotation builds a Protean field**                                                      | A plain annotation of `str`, `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `time` or `bytes`, or a collection of them, builds a Protean field. A `str` field with no \`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | None`refuses`""`, and an `int`or`float`field refuses`True`and`False\`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A rewritten field on a plain mixin becomes a field of the element**                                   | Protean 0.18 builds no field from a field function on a plain mixin, such as `note = String(max_length=5)` on a class that is neither a Protean element nor a Pydantic model. `protean upgrade` rewrites the declaration as an annotation, such as \`note: str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | None = field(max_length=5, default=None)`, `title: str`for`String(required=True)`or`qty: int = 3`for`Integer(default=3)`. `class Memo(NoteMixin, Aggregate)`then has each field with the mixin's default and options.`auto()`and`timestamp()`fields fill their own values. Any other field with no default is required, so`Memo()`raises`ValidationError`without it. A field declared`field(identifier=True)`replaces the added`id\`.                                                                                                                                                                                                                                                                                                                               |
| **A field on the element replaces a plain mixin's default**                                             | A plain mixin declares `note: str = "hi"`, and `class Memo(NoteMixin, Aggregate)` declares `note` with a field function such as `String()`. Protean 0.18 gave `Memo().note` the mixin's `"hi"`. The declaration on `Memo`, a field function or a `field()`, now sets the default, so with `note = String()` it is `None`. With `String(required=True)`, or `field()` with no default, `Memo()` raises `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | To keep the mixin's default, repeat it on the element class, as in `note = String(default="hi")` or `note: str = field(default="hi")`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Building an entity with a `timestamp()` field before `domain.init()` raises**                         | `protean upgrade` rewrites `DateTime(auto_now_add=True)` and `DateTime(auto_now=True)` as `timestamp()`. An entity with a `timestamp()` field raises `IncorrectUsageError` when you build it before `domain.init()` and its `part_of`, or the `part_of` of a parent entity, names a class by string. The message reads "`Entry` belongs to `Journal`, which is not resolved to a class yet. Call `domain.init()` before building `Entry`." The entity also raises `IncorrectUsageError` while a class in that `part_of` chain is not registered in a domain. In 0.18, the entity with the `auto_now` or `auto_now_add` field was built.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Call `domain.init()` before you build the entity, such as in a test fixture. When a module that `domain.init()` imports builds the entity at module level, `domain.init()` itself raises the error. Move that code into a function, and call the function after `domain.init()`. See [`timestamp`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp).                                                                                                                                                                                                                                                                                                                                                                                       |
| **A field annotation outside the legal list raises**                                                    | A field annotation outside the legal field types, such as `dict`, `Any`, `tuple[int, int]`, \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | str`or`Annotated[int, Field(...)]`, raises `IncorrectUsageError\` when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A field that names an entity or an aggregate raises**                                                 | An aggregate, an entity or a process manager raises `IncorrectUsageError` for a field that names an aggregate. A process manager, command, event, value object, projection or query raises it for a field that names an entity or an aggregate. An aggregate or entity builds a child entity field for an entity of the same aggregate. The check reads unions such as \`Customer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | None`, type arguments such as `list[Item]`, `Annotated`, type aliases, and the annotation written beside a `ValueObject(...)`field. A quoted name in a field's own type raises once it resolves, when the class statement runs or at`domain.init()`. The class statement checks a quoted annotation beside a `ValueObject(...)`field when the whole annotation resolves there. When any part does not resolve,`domain.init()`checks the annotation, and refuses only an entity or aggregate that is registered in the domain. On a process manager,`domain.init()`also refuses an unregistered one. On a command, an event, a value object, a projection, a query or a process manager, a`HasOne`, `HasMany`or`Reference\` field raises with the same message form. |
| **Numeric bounds must be finite numbers**                                                               | A `min_value`, `max_value`, `greater_than` or `less_than` that is NaN, infinite, a `decimal.Decimal` too large for a float, or an integer too long to write as text raises `ValidationError` keyed on the bound when you declare the field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Delete a `min_value` of minus infinity or a `max_value` of plus infinity. Replace any other non-finite bound with the finite number you meant, or delete it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`Dict` fields accept only JSON content**                                                              | A `Dict()` field without `value_type` raises `ValidationError` for content JSON cannot hold: a `datetime`, `Decimal`, set, tuple, enum member, non-finite float or non-`str` key. The check runs at construction and on assignment.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Convert each value before you assign it, as in `datetime.now().isoformat()`, `str(Decimal("9.99"))` or `Status.OPEN.value`. Write each key as a `str`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Free-form JSON annotations accept only JSON content**                                                 | A field annotated `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or \`dict[str, Any]                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | list[Any]`raises`ValidationError`for content JSON cannot hold, as`Dict()`does. The check covers a field that an element takes from a plain mixin, when the mixin annotates it with no value, with a plain default such as`None`, or with `field()`. The check skips a mixin's `field()`, or an annotation with no value, when a Pydantic model that is not a Protean element already inherits the mixin and the element inherits that model. An enricher that returns such a value makes `raise\_()`or`domain.process()\` raise.                                                                                                                                                                                                                                    |
| **An error inside a `dict` value names its key**                                                        | An error inside a `dict` value starts with the value's key in `repr` form, as in `item 'home':`. An error on a `dict` key names no item.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Compare the message with the new text, or match only the text after the `item '<key>':` start.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **Transition maps raise on commands, events and queries, and bind projections and process managers**    | A `transitions` map on a command, event or query, or `transitions={}` on a value object, raises `IncorrectUsageError` when Python creates the class. A projection or process manager refuses a move outside its map with `ValidationError`. `transitions={}` makes every state terminal.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Drop the map on a command, event, query or value object. On a projection or process manager, add each missing move to the map. Remove `transitions={}` where every change was meant to pass.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A `Status` transition map refuses a state outside its Enum**                                          | A `Status` field raises `IncorrectUsageError` when Python creates the class if its `transitions` map names a state outside its Enum or a member of another Enum. A map that is not a mapping from each state to a list of states raises too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Correct each state to a member of the field's Enum, or remove it. Replace a member of another Enum with the field's own member. Remove a `transitions` value that is not a mapping, such as `[]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A field default of the wrong type raises**                                                            | A field default that the field rejects raises `ValidationError` keyed on the field name when an aggregate, entity, command, event, projection, query or process manager is created without that value. A `String` or `Text` field with sanitizing on stores its default escaped.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Give each default the field's type, as in `String(default="5")`, `Date(default=date.today)` and `String(default=lambda: str(uuid4()))`. Declare an annotated field with a `None` default as \`note: str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A validator's `ValueError` on a `ValueObject` or `Reference` field is reported under the field name** | A validator's `ValueError` on a `ValueObject` or `Reference` field is reported under the field name. Assignment and `_update_data` raise `ValidationError`. The list holds every failing validator's message.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Catch `ValidationError` around assignments and `_update_data` calls. Read `e.messages["<field>"]` in place of `e.messages["_entity"]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A `Reference` field raises for an object of the wrong class**                                         | Assigning or passing a value that is not an instance of the target class to a `Reference` field raises `ValidationError` keyed `_entity`. `None` and the empty values `""`, `[]`, `()` and `{}` pass.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Assign an instance of the target class, or set the shadow attribute, such as `post_id`, to its identifier. Catch `ValidationError` in place of `AssertionError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Field validator errors carry a plain `dict` with dotted keys**                                        | A field validator's `ValidationError` gives `e.messages` as a plain `dict[str, list[str]]`. A list goes under the field name, and each key of a dict joins the field name with a dot, as in `{'t.code': ['has x']}`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Read the messages under the field name or the dotted key. Read a key that may be absent with `e.messages.get(key, [])`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A dict passed as a value object or `HasOne` entity gets dotted error keys**                           | `from_dict` raises `ValidationError` for a nested dict that does not fit a `ValueObject` field or a `HasOne` association. Each key has the outer field name as a prefix, such as `email.address`. The constructor [refuses the dict](#a-constructor-refuses-a-dict-where-an-object-is-expected). An invariant of the `HasOne` entity runs when the aggregate takes the entity, and its error keeps the key the invariant raises.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Read `e.messages["email.address"]` in place of `e.messages["address"]`. A field annotated with the value object, as in \`email: Email                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A plain value over an inherited field keeps the field's rules**                                       | A plain value with no annotation, such as `label = "x"` in the class body or on a plain mixin, now replaces only the default of a field inherited from another Protean element. With Pydantic 2.13 and later, Protean 0.18 dropped the field's other options, so `Child(label="abcdef")` was accepted over `label = String(max_length=3)`. It now raises `ValidationError`, as on the base. A value that the field rejects, such as `label = "abcdef"`, raises `IncorrectUsageError`. The error comes when Protean creates the class. When the field's annotation holds a name that does not resolve yet, a `time` field or a field declared with `field()` raises at `domain.init()` instead, and any other field raises `ValidationError` when you build an instance with the default. On a field with a `before`, `wrap` or `plain` Pydantic validator, a rejected value also raises `ValidationError` at that point. A function or a class with the name of the field raises too, and so does a Pydantic `Field(...)` on a plain mixin. So does any plain value over an inherited `timestamp()`, and any plain value other than `...` over an inherited `field(identifier=True)` or `auto(identifier=True)`. A `list`, `dict` or `set` in the class body raises, and a plain mixin can hold one. On an aggregate, an entity or a projection, any plain value over an inherited `ValueObject()`, `Reference()`, `HasOne()` or `HasMany()` field raises. A constant on another element class that comes with the field's class as a base follows the same rules as a value on a plain mixin. A mixin listed after a base also replaces a default that the base took from another mixin: with `class Shop(ShortLabels, Base)` and `class Branch(Shop, LongLabels)`, `Branch` takes the value of `LongLabels`, where 0.18 took the value of `ShortLabels`. | Give the field a value that it accepts. For other rules, declare the field on the subclass with its annotation, as in `label: str = field(default="abcdef", max_length=6)`. For a `list`, `dict` or `set`, use `tags: list[str] = field(default_factory=lambda: ["a"])`. Rename a function or a class that has the name of a field. Replace a Pydantic `Field(...)` with its plain value. Remove a value over a `ValueObject()` or an association field. To keep the default of the earlier mixin, set it in the body of the subclass. Remove the value over a `timestamp()` field, which Protean fills from the domain clock, and over an identifier.                                                                                                              |
| **Field defaults are checked when the class is created**                                                | A field declared by its annotation with a `list`, `dict` or `set` default, a function or class as the default, or a default the field rejects raises `IncorrectUsageError` when Protean creates the class. `field(default_factory=f)` raises it when `f` has a parameter with no default.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Use `field(default_factory=...)` for a mutable or computed default, and give a default the field accepts, such as \`note: str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **`error_messages` texts are keyed by the argument that declares the check**                            | An `error_messages` key that names no check of the field, a text with an unknown placeholder or a literal brace raises `IncorrectUsageError` when the class is created. A field's `error_messages` text now replaces the default message.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Rename `invalid` to `type` and `invalid_choice` to `choices`. Remove keys for checks the field does not declare. Write `{{` and `}}` for a literal brace. See [`error_messages`](https://docs.proteanhq.com/dev/reference/fields/arguments/#error_messages).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`StdlibDatetime` and `OptionalStdlibDatetime` are removed**                                           | Importing `StdlibDatetime` or `OptionalStdlibDatetime` from `protean.utils` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Annotate the field `datetime` or \`datetime                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **`Outbox`, `ProcessedMessage` and `MessageHeaders` store times in UTC**                                | A time given with another offset, such as `+05:30`, reads back as the same instant in UTC. A time given with no offset is taken as UTC and reads back with the UTC offset. Comparing it with a `datetime` that has no offset raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Compare the instant, and give the other `datetime` an offset. Code that read the original offset from one of these fields stores the offset in a field of its own.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`Outbox` and `ProcessedMessage` refuse an empty string**                                              | Building an `Outbox` with `id`, `message_id`, `stream_name`, `type`, `status` or `target_broker` set to `""`, or a `ProcessedMessage` with `id`, `message_id` or `handler` set to `""`, raises `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Pass the value. Where `[outbox] broker` is `""` or `external_brokers` holds `""`, name a configured broker. Protean fills the other fields of the rows it writes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A dict field cannot be unique**                                                                       | `domain.init()` raises `IncorrectUsageError` for a field that can hold a dict and sets `unique=True`, on every database. It raises the same error for an `Index` with `unique=True` whose key is a dict field, or a nested value object with a dict field. The rule covers concrete aggregates, entities and projections. In 0.18, `domain.init()` accepted these declarations. For a `Dict()` or `dict[str, int]` field with `unique=True`, creating the column that Protean generates then failed on PostgreSQL, SQL Server, MySQL and MariaDB. SQLite and the memory database stored the field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Hold the keys that must be unique in a [value object with required fields](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique), and declare the value object field on the aggregate, entity or projection itself with `unique=True`. When the keys are not known in advance, remove `unique=True`. For an existing table or a custom database model, see [Replace a unique dict field in an existing table](#replace-a-unique-dict-field-in-an-existing-table).                                                                                                                                                                                                                                                                                      |
| **A unique value object needs required, plain fields**                                                  | `domain.init()` raises `IncorrectUsageError` for a value object field with `unique=True` when a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. The error is the same on every database. The rule covers concrete aggregates, entities and projections. SQL databases now enforce the uniqueness, as [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint) describes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Make each of those fields required and give each `str` one a `max_length`, or move the fields that identify the value into a value object of their own. For an existing table, follow the steps in that section.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |

### Server

| What changed                                                                   | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **The server stops when an outbox table is missing**                           | With the outbox on, the server stops at startup with `ConfigurationError` when a managed database provider has no outbox table, including a provider that stores no aggregate.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Run `protean db setup` before you start the server. On a database under migrations, run `protean db migrate` and `protean db upgrade`.                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Outbox retries follow every `[outbox.retry]` setting**                       | The first retry of a failed publish waits `base_delay_seconds`, half its 0.18 wait. Later waits grow by `backoff_multiplier` and stop at `max_backoff_seconds`, 60 seconds by default where 0.18 stopped at 3600. With the default `jitter = true`, each wait varies by up to `jitter_factor`. The outbox processor raises `ConfigurationError` at startup for an unknown key or an out-of-range value under `[outbox.retry]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Set `base_delay_seconds`, `backoff_multiplier` and `max_backoff_seconds` to the schedule you want, and `jitter = false` for exact waits. Correct or remove each key the startup error names.                                                                                                                                                                                                                                                                                                                                                                                 |
| **The server runs async commands under stream subscriptions**                  | With `default_subscription_type = "stream"`, the server runs the handler of every command submitted for asynchronous processing. In 0.18 a command was stored and never ran when a stream subscription read its stream category. It did run when an event store subscription read the category. Command handlers in one stream category share one subscription, which takes its settings, such as `subscription_type`, from the first handler registered. `domain.process()` raises `TransactionError` when no Unit of Work is active and the outbox row cannot be saved. It raises `ValidationError` when the command's `sequential_by` value cannot name a partition.                                                                                                                                                                                                                                                                                                                                      | Upgrade the server with the application. Submit again each command that never ran and is still needed. Leave out the commands in a stream category that an event store subscription read, because a second submission runs them twice. Give a command a new idempotency key if it had one, because 0.18 recorded the old key as `success` and a repeat of that key is not queued. Before the upgrade, remove any code that repeats the work of an async command that never ran.                                                                                              |
| **Outbox reconcile rejects an unknown provider**                               | When the domain has an outbox, `reconcile_outbox()` raises `ConfigurationError` for a provider with no outbox. `protean outbox reconcile --provider` prints the message on stderr and exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Correct the provider name, or catch `ConfigurationError` where the provider may have no outbox.                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Deleting an absent broker raises `KeyError`**                                | `del domain.brokers[name]` for a name that is not configured raises `KeyError` naming the key, before and after `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Use `pop()` with a default, as in `domain.brokers.pop("notifications", None)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Idle event-store subscriptions wait up to 1 second between reads**           | An idle event-store subscription waits longer after each empty read, up to `max_tick_interval`, 1 second by default. A new event in an idle category can take up to 1 second longer to reach its handler, and shutdown up to 1 second longer.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Set `max_tick_interval = 0` under `[server.event_store_subscription]` to keep the wait at `tick_interval`, as in 0.18. With the default `tick_interval` of 0, the subscription reads again at once after an empty read.                                                                                                                                                                                                                                                                                                                                                      |
| **`domain.caches` and `cache_for()` return a `Cache`**                         | `domain.caches[<name>]` and `domain.cache_for(Projection)` return a `Cache` from `protean.infra.cache`. `isinstance(cache, RedisCache)` is false, and adapter attributes such as `.r` are absent.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Get the native client with `cache.get_connection()` and the adapter with `cache._adapter`. Pass `ttl` to `add` or `set_ttl` per call.                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`flush_all()` is now `clear()`**                                             | Calling `flush_all()` on a cache or a cache adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Call `clear()`, as in `domain.cache_for(OrderSummary).clear()`. A custom cache adapter implements `clear()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`IdempotencyStore.flush()` preserves unrelated Redis keys**                  | `IdempotencyStore.flush()` deletes only keys under the `idempotency:` prefix and keeps other keys in the Redis database.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Delete unrelated keys separately, or clear the whole database with your own Redis client.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **An async command's idempotency key is `accepted` until a worker handles it** | With `command_processing = "async"`, after `domain.process(command, asynchronous=True, idempotency_key=key)`, `domain.idempotency_store.check(key)` returns the status `accepted` until a worker's subscription handles the command. 0.18 recorded `success` before any handler ran. When the subscription records `success`, the entry keeps the position that `domain.process()` returned. With no `accepted` entry, an event store subscription records the command's position in its stream, where 0.18 recorded `True`, and a stream subscription records no result.                                                                                                                                                                                                                                                                                                                                                                                                                                    | Accept both `accepted` and `success` where code reads the status to find a submitted command. Wait for `success` where it needs a handled command. Update code that compares the result with `True`.                                                                                                                                                                                                                                                                                                                                                                         |
| **A cache's config no longer gains a `"cache"` key**                           | `domain.config["caches"][<name>]` holds only the configured keys, so reading its `"cache"` key raises `KeyError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Read the `"provider"` key, or check `domain.caches[<name>].capabilities` for the behaviour you need.                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Import `Caches` from `protean.infra`**                                       | Importing `Caches` from `protean.adapters.cache` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Import it with `from protean.infra import Caches`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A rebuild of every projection checks caches first**                          | `protean projection rebuild` without `--projection` and `domain.rebuild_all_projections()` raise `NotSupportedError` before they truncate any projection when a cache-backed projection's cache lacks `CacheCapabilities.PATTERN_MATCH`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Rebuild the other projections one at a time with `--projection`, or move that projection to a cache that supports `PATTERN_MATCH`.                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`domain.brokers` returns `Broker` services**                                 | `domain.brokers[name]` returns a `Broker` service from `protean.infra.broker`. Reading an adapter-only attribute such as `redis_instance` or `conn_info` on it fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Call the `Broker` service's methods. A broker adapter subclasses `BrokerPort` and implements the public methods (`publish`, `read`, `ack` and the rest) in place of the underscore hooks.                                                                                                                                                                                                                                                                                                                                                                                    |
| **`Brokers` moved to `protean.infra`**                                         | `from protean.adapters.broker import Brokers` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Import `Brokers` from `protean.infra`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Broker `health_stats()` is now `health()`**                                  | Calling `health_stats()` on `domain.brokers[name]` fails. The two Redis brokers count `total_messages` on fewer streams.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Call `domain.brokers[name].health()`. It returns the same keys. A custom adapter implements `health()` and returns a `BrokerHealth` record in place of a dict.                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Broker `info()` is now `consumer_groups()`**                                 | `domain.brokers[name].info()` raises `AttributeError` and has no public replacement. `protean subscriptions status` reports an inline-broker subscriber as `lagging` while a delivered message waits for its acknowledgement.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Remove calls to `info()` on the service. A custom adapter implements `consumer_groups()`, which returns a dict of `ConsumerGroupInfo` keyed by group name.                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Broker `read()` takes `limit`**                                              | Passing `no_of_messages=` to a broker's `read()` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Rename the argument to `limit`: `broker.read("orders", "billing", limit=10)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **The Redis broker reads pending messages before new ones**                    | `RedisBroker.read()` returns this consumer's pending messages first, oldest first. A nacked or reclaimed message comes back on the next tick. Code that reads and never acks gets the same pending messages back once `limit` or more are pending.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Ack each message after you handle it. Fix a failing dead-letter publish, because `messages_per_tick` or more pending messages then stop new-message handling.                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Broker `read_blocking()` and `read_blocking_streams()` take `limit`**        | Passing `count=` to `read_blocking()` or `read_blocking_streams()` fails. A broker that declares `BLOCKING_READ` without subclassing `BlockingReadPort` raises `ConfigurationError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Rename `count` to `limit`. A custom broker that declares `BLOCKING_READ` or `ENTERPRISE_STREAMING` subclasses `BlockingReadPort` and implements `read_blocking` and `read_blocking_streams`.                                                                                                                                                                                                                                                                                                                                                                                 |
| **Broker partition methods move to `PartitioningPort`**                        | `domain.brokers[name]` has no public partition methods. A broker that declares `STREAM_PARTITIONING` without subclassing `PartitioningPort` raises `ConfigurationError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Check `BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities`, then call `partition_keys` on `broker._adapter`. A custom broker subclasses `PartitioningPort` and implements its nine public methods.                                                                                                                                                                                                                                                                                                                                                                |
| **`retention_maxlen` is removed**                                              | A `retention_maxlen` key in server config is ignored, a profile that sets it raises `ConfigurationError` at startup, and `retention_maxlen=` in code raises `TypeError`. Each subscription now trims its stream after every batch. A handler added in a later deploy does not see entries already trimmed. The event store keeps the full history of domain events. When a handler declares `sequential_by` on a category, every handler on that category reads per-key partition streams, and those streams are not trimmed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Delete every `retention_maxlen` setting and argument. Delete a consumer group whose handler is gone with `XGROUP DESTROY`. A group that never read stops every trim of its stream.                                                                                                                                                                                                                                                                                                                                                                                           |
| **Broker `ack()` and `nack()` take `message_id`**                              | A call to `ack()` or `nack()` that passes `identifier=` by keyword raises `TypeError`. A call that passes the argument by position works unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Rename the keyword `identifier=` to `message_id=`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **Broker `redis_instance` is replaced by `get_connection()`**                  | `domain.brokers[name]` is a `Broker` service with no `redis_instance` attribute, so reading it raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Call `domain.brokers[name].get_connection()`. It returns the Redis client on the two Redis brokers and `None` on the inline broker.                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Broker `_data_reset()` is now `clear()`**                                    | Test cleanup that calls `_data_reset()` on a broker raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Call `clear()` on each broker. A custom adapter implements `clear()` in place of `_data_reset()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Broker `ensure_connection()` is now `reconnect()`**                          | A call to `domain.brokers[name].ensure_connection()` raises `AttributeError`. The `Broker` service has no public `reconnect()` either.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Drop the call. The service calls `reconnect()` once and retries after a connection error in `publish`, `read`, `get_next`, `ack`, `nack`, `read_blocking` and `read_blocking_streams`. A custom adapter implements `reconnect()` in place of `_ensure_connection()`.                                                                                                                                                                                                                                                                                                         |
| **Broker `close()` is called through `domain.brokers.close()`**                | A call to `domain.brokers[name].close()` raises `AttributeError`. The `Broker` service has no public `close()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Call `domain.brokers.close()`, which closes each broker. A custom adapter still implements `close()`, and the `BrokerPort` default does nothing.                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **Broker `dlq_inspect()` is now `dlq_get()`**                                  | A call to `dlq_inspect()` on the `Broker` service raises `AttributeError`. The Observatory's OpenAPI operation ID for `GET /api/dlq/{dlq_id}` is now `dlq_get_api_dlq__dlq_id__get`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Rename the call, and the method on a custom broker, to `dlq_get()`. The arguments do not change. Regenerate an API client built from the Observatory's OpenAPI document.                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Broker `dlq_trim()` takes a cutoff time**                                    | `dlq_trim()` raises `TypeError` for a Redis stream ID and `ValueError` for a naive `datetime`. It removes the entries that failed before `older_than` and returns how many it removed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Pass `older_than` as a timezone-aware `datetime`, such as `datetime(2026, 1, 1, tzinfo=UTC)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **The inline broker keeps its DLQ on `{stream}:dlq`**                          | On the inline broker, `get_dlq_messages()`, `reprocess_dlq_message()` and `_dead_letter_queue` are gone. An entry's `dlq_id` is its ID on the DLQ stream, and `dlq_depth()` counts entries, so a DLQ alert threshold can fire.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Call `dlq_list()` and `dlq_replay()` on the `Broker` service. Read the original message ID from `original_id`.                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A handler's DLQ overrides take effect**                                      | With `[server.dlq] enabled = true`, the maintenance task trims and checks a handler's DLQ stream by the handler's `dlq_retention_hours` and `dlq_alert_threshold`, where 0.18 used the `[server.dlq]` values. A shorter retention deletes older entries in the first cycle after the upgrade. With or without `[server.dlq]`, a value that is not a positive integer raises `ConfigurationError` when the engine starts. This includes a value from an environment variable, such as `"${DLQ_HOURS}"`, because it is a string.                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Before you upgrade, check both keys in each handler's `subscription_config`, and in the `[server.subscriptions.<HandlerName>]` section of each event handler, projector and process manager. Write each value as an integer. Remove a key to keep the `[server.dlq]` value.                                                                                                                                                                                                                                                                                                  |
| **An invalid `[server.dlq]` value raises `ConfigurationError`**                | With `[server.dlq] enabled = true`, the engine raises `ConfigurationError` when it starts if `retention_hours`, `alert_threshold` or `check_interval_seconds` is not a positive whole number, or if `alert_callback` is set to a value that is not a string. A `dlq` value that is not a table always raises. `protean eventstore dlq replay` builds an engine, so the command fails with the same error and the position stays exhausted. For a number that `int()` refuses, such as `"7d"`, an `alert_callback` such as `5`, or a `dlq` value that is not a table, 0.18 started without the maintenance task and logged the error at DEBUG. For the other values, 0.18 ran the task. It read `true` and `1.5` as `1`, and `alert_callback = false` or `0` as no callback. It accepted zero or a negative number for each of the three numeric keys. A zero or negative `retention_hours` set the trim cutoff to the current time or later. On the Redis broker, an entry of any age could then be deleted. | Correct the key that the message names. Write a whole number of at least 1, such as `168`. Remove `alert_callback` to run without a callback. A string that holds a whole number, such as `"24"` from `"${DLQ_HOURS}"`, stays valid. To run without the task, set `enabled = false`. Before you start a task that 0.18 left off, check `retention_hours` and each handler's `dlq_retention_hours`, which overrides it for the handler's DLQ stream. The first maintenance cycle deletes the entries older than the retention of their stream.                                |
| **`[server.dlq]` needs a broker with dead-letter queues**                      | With `[server.dlq] enabled = true` and no configured broker that supports dead-letter queues, the engine raises `ConfigurationError` at startup. 0.18 started without the maintenance task and logged nothing. The Redis PubSub broker does not support dead-letter queues. `protean eventstore dlq replay` and `protean.testing.drain()` each build an engine, so they fail the same way. A value from an environment variable, such as `"${DLQ_ON}"`, is a string, and any non-empty string counts as enabled.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Set `enabled = false` under `[server.dlq]`, as a boolean without quotes, or configure a broker that supports dead-letter queues, such as `inline` or `redis`.                                                                                                                                                                                                                                                                                                                                                                                                                |
| **DLQ depth counts subscriber and backfill DLQs**                              | `dlq_depth` counts the entries in a subscriber's `{stream}:dlq` on the subscriber's own broker, where it was always `0`. With priority lanes on, the `dlq_depth` of a stream subscription adds the entries in `{stream}:{backfill_suffix}:dlq`. A stream subscription on a broker other than Redis, and a `sequential_by` category with no partition left, report their DLQ entries too. `protean subscriptions status`, `/readyz`, the Observatory and the `protean_subscription_dlq_depth` metric report the new counts, so an alert on a depth above 0 can start to fire.                                                                                                                                                                                                                                                                                                                                                                                                                                 | List the entries with [`protean dlq list`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md). Clear them with `protean dlq replay` or `protean dlq purge`.                                                                                                                                                                                                                                                                                                                                                                                                     |
| **The Observatory DLQ endpoints reach a subscriber's named broker**            | The Observatory's DLQ tab and `/api/dlq` endpoints use a subscriber's `{stream}:dlq` on the broker its `broker=` option names, where 0.18 used the `default` broker only. `GET /api/dlq` lists those entries, so `total_count` can rise. With `?subscription=`, it can fall, because handlers that share a stream on one broker no longer repeat its entries. `POST /api/dlq/replay-all` and `DELETE /api/dlq` replay and delete them. The inspect, replay, replay-all and purge endpoints return 500 when a named broker they read fails. When no DLQ stream of the requested subscription is on a broker with dead letter queue support, the request returns 501 from `GET /api/dlq` and 503 from replay-all and purge, where 0.18 returned 200 if `default` had support. When only `default` lacks support, a request that covers a stream on a broker with support is served, where 0.18 returned 501 or 503.                                                                                            | Before you run a script that calls replay-all or purge for a subscriber on another broker, list the entries with `GET /api/dlq?subscription=<stream>&limit=200`. When `total_count` is above 200, read the next pages with `offset`. In a client that reads 501 or 503 as "no DLQ support", expect the new status for each case.                                                                                                                                                                                                                                             |
| **The Observatory trace routes answer an unreachable Redis with 503**          | The Observatory trace routes return 503 with `{"error": "Redis not available"}` when a Redis call raises `redis.exceptions.ConnectionError`. `GET /stream` sends one `error` event and ends the body.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Check for 503 in a client or health check that read a 500 from a trace route as "Redis is down".                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`Caches.get_connection()` raises `ConfigurationError` for an unknown cache** | `domain.caches.get_connection()` and `domain.connection_for()` on a cache-backed projection raise `ConfigurationError` for an unknown cache name. An adapter's own `KeyError` propagates unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Catch `ConfigurationError` in place of `AssertionError`. Correct the cache name, or add a `[caches.<name>]` table to the domain configuration.                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`get_logger()` events render once**                                          | After `configure_logging()`, a `get_logger()` JSON line holds the event's fields at the top level. A query that parses the `event` field as JSON stops matching. A `caplog` record holds the event dict in `record.msg`. A `dict_config` handler with a plain `logging.Formatter` writes the event dict's `repr`. Under a `dict_config`, a field that a logging filter writes, such as `trace_id`, is missing from `get_logger()` lines. A stock `QueueHandler` that code attaches in front of Protean's handlers writes the event's fields inside the line's `event` string. A stock `QueueHandler` that a `dict_config` declares, with no formatter, `prepare()` or `format()` of its own, keeps the event dict in `record.msg` and does not set `record.message`.                                                                                                                                                                                                                                         | Read log fields from the top level of the line. In tests, read `record.msg["event"]`. Give a `dict_config` handler a `structlog.stdlib.ProcessorFormatter` with a renderer. Pass `extra_processors=[protean_otel_processor]` to `configure_logging()` to put the trace ids on `get_logger()` lines. For a `QueueHandler` attached in code, override `prepare()` to return a copy of the record that keeps the event dict in `record.msg`. In an `enqueue()` override or a handler behind the queue, call `record.getMessage()` to get the text in place of `record.message`. |
| **`get_logger()` access events are sampled once**                              | With `[logging.sampling]` enabled, more `structlog.get_logger()` events on `protean.access` and the loggers under it, such as `protean.access.http`, reach the logs. In 0.18, the filter on `protean.access` sampled an event a second time, and the formatter on Protean's handlers did the same for a logger under it. A `default_rate` of `0.5` now keeps half of them, where 0.18 kept a quarter. The always-keep rules now keep slow events, failed events logged below `ERROR`, and events that match `critical_streams`, where 0.18 dropped most of them at a low `default_rate`. An event on which your code sets `sampling_decision`, `sampling_rule` and `sampling_rate` is now always kept, where 0.18 sampled it. On a logger under `protean.access` other than `protean.access.http`, [`sampling_decision` alone](https://docs.proteanhq.com/dev/reference/logging/#events-that-carry-sampling_decision) has the same effect.                                                                   | Lower `default_rate` if the log volume is too high. The setting also applies to Protean's own `protean.access` and `protean.access.http` events. Create and bind your loggers after `domain.configure_logging()` runs, because a logger bound earlier [keeps its old processor chain](https://docs.proteanhq.com/dev/reference/logging/#loggers-created-before-configuration).                                                                                                                                                                                               |
| **An empty `redact` list masks the default keys**                              | With `redact = []` or `redact = false` under `[logging]`, or `configure_logging(redact=[])`, the values of the [default redact keys](https://docs.proteanhq.com/dev/reference/logging/#default-redact-keys), such as `password` and `session`, are logged as `[REDACTED]`. In 0.18 these settings turned redaction off.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Log a value you need to read under a field name that is not a default redact key. To turn redaction off in your own process, call `domain.configure_logging(redact=None)` before `domain.init()`. Commands that apply `[logging]`, such as `protean server`, still mask the keys.                                                                                                                                                                                                                                                                                            |
| **Each `configure_logging()` call sets the access sampling filters**           | Each `Domain.configure_logging()` call removes every `TailSamplingFilter` from the `protean.access` and `protean.access.http` loggers, including one you attached by hand or declared in the call's `dict_config`. The call then attaches a new filter to both loggers when its own `[logging.sampling]` settings enable sampling. `domain.init()` does the same when it configures logging. In 0.18 a filter you attached stayed, and `protean.access` kept the filter of the first call that enabled sampling.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Move the settings of a filter you attached to `[logging.sampling]`, or attach the filter after the last `Domain.configure_logging()` call. When several domains share a process, give each one the same `[logging.sampling]` settings, or call `configure_logging()` last on the domain whose settings you want.                                                                                                                                                                                                                                                             |
| **Access lines can come from serving processes only**                          | Nothing changes in 0.19 until you set the new `scope` key under [`[logging.access]`](https://docs.proteanhq.com/dev/reference/logging/#loggingaccess). Its default, `"always"`, logs one INFO `access.handler_completed` line in every process each time a command handler, event handler, query handler or projector completes in time. A later release warns when `scope` is unset. A release after that one changes the default to `"server"`. After that change, a handler that a script runs through `domain.process()` or `domain.dispatch()` logs no INFO access line. A projector logs none either when `protean projection rebuild` runs it, or when a script calls `domain.rebuild_projection()`.                                                                                                                                                                                                                                                                                                  | Set `scope = "server"` to adopt the coming default now. Handlers that run in the engine, as under `protean server`, or in an HTTP request through `DomainContextMiddleware` keep the lines. Set `scope = "always"` to keep the lines in every process after the default changes.                                                                                                                                                                                                                                                                                             |
| **A query outside a domain context follows the `[logging]` settings**          | A query handler that `domain.dispatch()` runs outside a domain context now uses the `[logging]` settings of its domain. In 0.18 it used the built-in defaults, 500 ms for `slow_handler_threshold_ms`, 100 ms for `slow_query_threshold_ms` and 500 characters for `slow_query_truncate_chars`. With a lower handler threshold, such a run can now log at `WARNING`, where 0.18 logged it at `INFO`. With a higher handler threshold, or `0`, a run that 0.18 logged as slow can now log at `INFO`. The SQLAlchemy `slow_query` lines of such a run follow the two slow-query keys.                                                                                                                                                                                                                                                                                                                                                                                                                          | Check `slow_handler_threshold_ms` and `slow_query_threshold_ms` if you alert on slow queries that run outside a domain context.                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A malformed `slow_handler_threshold_ms` counts as 500 ms**                   | When [`slow_handler_threshold_ms`](https://docs.proteanhq.com/dev/reference/logging/#logging-config-section) is not a number, such as an empty string from an unset environment variable, the threshold is 500 ms. A handler run then logs its access line, and a run over 500 ms logs at `WARNING`. In 0.18, a run inside a domain context logged no access line with such a value, unless the run failed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Set `slow_handler_threshold_ms` to a number, or to `0` to turn off slow-handler lines.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

### Testing

| What changed                                                    | Error or symptom                                                                                                                                                                                                                                                                                                                                    | Fix                                                                                                                                                                                        |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **`--protean-env` wins over `PROTEAN_ENV`**                     | `pytest --protean-env memory` applies the `[memory]` overlay when the shell already sets `PROTEAN_ENV`. In 0.18 the shell's value applied. A `--protean-env` in pytest's `addopts` wins over the shell too, and the option wins over a `PROTEAN_ENV` that a plugin such as pytest-env sets.                                                         | To select the environment from the shell, remove `--protean-env` from `addopts`, `PYTEST_ADDOPTS` and the pytest command.                                                                  |
| **A domain imported in `conftest.py` applies the test overlay** | The pytest plugin sets `PROTEAN_ENV` before it loads `conftest.py`. When the shell sets no `PROTEAN_ENV`, a domain that `conftest.py` imports at module level applies the `[test]` overlay, or the one `--protean-env` names, where 0.18 used the base configuration. `os.environ.setdefault("PROTEAN_ENV", ...)` in a `conftest.py` has no effect. | Check that the `[test]` overlay names the adapters the tests need. In `conftest.py`, assign `os.environ["PROTEAN_ENV"]` before the domain import, or set `addopts = --protean-env=<name>`. |

### Database names before and after

The database port, its adapters and the options that point at it use the word "database". There are no aliases.

| Before                                                | After                                                                                                                                                                        |
| ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `protean.port.provider`                               | `protean.port.database`                                                                                                                                                      |
| `ProviderPort`                                        | `DatabasePort`                                                                                                                                                               |
| `RawQueryProviderPort`                                | `RawQueryDatabasePort`                                                                                                                                                       |
| `ProviderHealth`                                      | `DatabaseHealth`                                                                                                                                                             |
| `BaseProvider`                                        | Removed. See [`BaseDatabase` is removed, and `domain.databases[name]` returns a `Database` service](#basedatabase-is-removed-domaindatabasesname-returns-a-database-service) |
| `protean.adapters.repository`                         | `protean.adapters.database`                                                                                                                                                  |
| `MemoryProvider`                                      | `MemoryDatabase`                                                                                                                                                             |
| `SAProvider`                                          | `SADatabase`                                                                                                                                                                 |
| `PostgresqlProvider`                                  | `PostgresqlDatabase`                                                                                                                                                         |
| `SqliteProvider`                                      | `SqliteDatabase`                                                                                                                                                             |
| `MssqlProvider`                                       | `MssqlDatabase`                                                                                                                                                              |
| `MysqlProvider`                                       | `MysqlDatabase`                                                                                                                                                              |
| `ESProvider`                                          | `ESDatabase`                                                                                                                                                                 |
| `Providers`, `domain.providers`                       | `Databases` in `protean.infra`, `domain.databases`                                                                                                                           |
| `protean.infra.registry.providers`                    | `protean.infra.databases`                                                                                                                                                    |
| Entry-point group `protean.providers`                 | `protean.databases`                                                                                                                                                          |
| `provider=` on an aggregate, projection or subscriber | `database=`                                                                                                                                                                  |
| `provider=` on an entity                              | Removed. See [An entity takes no `database` option](#an-entity-takes-no-database-option)                                                                                     |
| `meta_.provider`                                      | `meta_.database`                                                                                                                                                             |
| `database=` on a repository or database model         | `database_type=`                                                                                                                                                             |
| `meta_.database` on a repository or database model    | `meta_.database_type`                                                                                                                                                        |
| `protean.utils.Database`                              | A string, such as `"postgresql"`, or a dialect's `database_type`                                                                                                             |
| `SAProvider.databases`                                | Each dialect's `database_type`, such as `PostgresqlDatabase.database_type`                                                                                                   |
| `protean.utils.Cache`                                 | A string, such as `"redis"`                                                                                                                                                  |
| `__broker__` on a broker class                        | `broker_type`                                                                                                                                                                |

### Event store calls before and after

`domain.event_store` is the `EventStore` service. A call on the adapter that the removed `store` property returned becomes a call on the service:

| 0.18 call on the adapter from `store`  | 0.19 call                                                                              |
| -------------------------------------- | -------------------------------------------------------------------------------------- |
| `read(stream)`                         | `domain.event_store.read(stream)`                                                      |
| `read_all(stream)`                     | `domain.event_store.read_all(stream)`                                                  |
| `read_last_message(stream)`            | `domain.event_store.read_last_message(stream)`                                         |
| `append(message)`                      | `domain.event_store.append(message)`                                                   |
| `load_aggregate(cls, identifier)`      | `domain.event_store.load_aggregate(cls, identifier)`                                   |
| `create_snapshot(cls, identifier)`     | `domain.event_store.create_snapshot(cls, identifier)`                                  |
| `create_snapshots(cls)`                | `domain.event_store.create_snapshots(cls)`                                             |
| `trace_causation(message_id)`          | `domain.event_store.trace_causation(message_id)`                                       |
| `trace_effects(message_id)`            | `domain.event_store.trace_effects(message_id)`                                         |
| `build_causation_tree(correlation_id)` | `domain.event_store.build_causation_tree(correlation_id)`                              |
| `verify()`                             | `domain.event_store.verify()`                                                          |
| `stream_head_position(category)`       | `domain.event_store.category_head_position(category)`                                  |
| `category(stream)`                     | `domain.event_store.category(stream)`                                                  |
| `_data_reset()`                        | `domain.event_store.clear()`                                                           |
| `_stream_identifiers(category)`        | No public replacement. A custom event store adapter implements `stream_ids(category)`. |
| `close()`                              | `domain.event_store.close()`                                                           |

______________________________________________________________________

### IR field entries before and after

IR v0.5.0 gives the kind `standard` to each field that holds a plain value, with a `type` that names the value. An `Auto()` field and the added `id` keep the kind `auto`, and their `type` names the value too. A fact event's copy of either one has the kind `standard`. A value object, a collection of value objects and an association keep a kind of their own. A collection of value objects has no `type`. Each `Customer` field below shows one kind of change.

| Field                                                                                | v0.4.0 entry                           | v0.5.0 entry                                                    |
| ------------------------------------------------------------------------------------ | -------------------------------------- | --------------------------------------------------------------- |
| `title = Text()`                                                                     | kind `text`, type `Text`               | kind `standard`, type `String`                                  |
| `sku = Identifier()`                                                                 | kind `identifier`, type `Identifier`   | kind `standard`, type `String`                                  |
| the added `id`, with the `identity_type` `string` and the `identity_strategy` `uuid` | kind `auto`, type `Auto`               | kind `auto`, type `String`, `max_length` 36                     |
| the added `id`, with the `identity_type` `integer`                                   | kind `auto`, type `Auto`               | kind `auto`, type `Integer`                                     |
| the added `id`, with the `identity_type` `uuid`                                      | kind `auto`, type `Auto`               | kind `auto`, type `UUID`                                        |
| `tracking_id = Auto()`                                                               | kind `auto`, type `Auto`               | kind `auto`, type `String`, `"nullable": true`                  |
| `state = Status(CustomerState)`, with string values                                  | kind `status`, type `Status`           | kind `standard`, type `String`                                  |
| `tier = Status(Tier)`, with integer values                                           | kind `status`, type `String`           | kind `standard`, type `Integer`                                 |
| `rating = Custom(int)`                                                               | kind `custom`, type `Integer`          | kind `standard`, type `Integer`                                 |
| `notes: list[str]`                                                                   | kind `list`, type `List`               | kind `standard`, type `List`                                    |
| `scores: dict[str, int]`                                                             | kind `dict`, type `Dict`               | kind `standard`, type `Dict`                                    |
| `tags: set[str]`                                                                     | kind `standard`, type `String`         | kind `standard`, type `Set`, `content_type` `String`            |
| `addresses: set[Address]`                                                            | kind `standard`, type `String`         | kind `value_object_set`, `target` and `content_type` `Address`  |
| `address_book = Dict(value_type=ValueObject(Address))`                               | kind `dict`, type `Dict`               | kind `value_object_dict`, `target` and `content_type` `Address` |
| `external_id: uuid.UUID`                                                             | type `String`                          | type `UUID`                                                     |
| `opens_at: datetime.time`                                                            | type `String`                          | type `Time`                                                     |
| `grace: datetime.timedelta`                                                          | type `String`                          | type `Duration`                                                 |
| `avatar: bytes`                                                                      | type `String`                          | type `Bytes`                                                    |
| `priority: Priority`, an enum with integer values                                    | type `String`                          | type `Integer`                                                  |
| `opens: list[datetime.time]`                                                         | kind `list`, `content_type` `time`     | kind `standard`, `content_type` `Time`                          |
| `priorities: list[Priority]`                                                         | kind `list`, `content_type` `Priority` | kind `standard`, `content_type` `Integer`                       |
| `weights = List(content_type=float)`                                                 | kind `list`, type `List`               | kind `standard`, type `List`                                    |
| \`nickname: str                                                                      | None = None\`                          | no `nullable` key                                               |
| `stops: list[Address]` on a value object                                             | kind `list`, type `List`               | kind `value_object_list`, `target` and `content_type` `Address` |

The `address_book` entry in a v0.5.0 IR reads:

```
"address_book": {
  "content_type": "Address",
  "default": "<callable>",
  "kind": "value_object_dict",
  "target": "customers.Address"
}
```

## Stored names, table names and SQL indexes move to a database model

`protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function from each element to its database models. The command removes each option after it writes the replacement, so the tables and columns keep their names. The examples use PostgreSQL.

The command drops `referenced_as` from a value object when no aggregate, entity or projection under the project root holds it in a field of its own. The project root is the nearest folder at or above `<path>` that holds `pyproject.toml`. When no folder holds one, pass the folder that holds every module of the project.

A stored name becomes a column on the model for the database:

```
# fragment
# Before
class Customer(Aggregate):
    name = String(max_length=50, referenced_as="full_name")


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerPostgresqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
):
    name = sa.Column("full_name")
```

A table name becomes an option of the model with no `database_type`:

```
# fragment
# Before
class Customer(Aggregate, schema_name="crm_customers"):
    name = String(max_length=50)


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass
```

An SQL index becomes an entry in the `indexes` of the model:

```
# fragment
# Before
class Customer(
    Aggregate,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_name ON customer (name)")],
):
    name = String(max_length=50)


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_name ON customer (name)")],
):
    pass
```

### Check the result

1. Fix each `OLD_REFERENCED_AS`, `OLD_ELEMENT_SCHEMA_NAME` and `OLD_ELEMENT_RAW_INDEX` line that the command prints as left unchanged. The [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/#stored-names-table-names-and-indexes-left-unchanged) lists the reasons.
1. When another module registers the element, such as a test module that calls `test_domain.register(Customer)`, register each new model there too.
1. Run `protean db check` against a database that holds the old tables.

## Outbox claim order

The outbox processor used to claim rows by priority alone. Rows of the same priority came back in whatever order the database returned them, so on PostgreSQL one aggregate's events could be published out of commit order.

`claim_batch` and `find_unprocessed` now order rows by:

1. `priority`, highest first.
1. `created_at`, oldest first.
1. `sequence_number`, lowest first.
1. `id`, lowest first.

The last key, `id`, says nothing about commit order. It only makes the order the same on every run when the other three keys tie.

The Unit of Work now writes `sequence_number` on every outbox row. It holds the event's position within its commit: 0 for the first event, 1 for the next, and so on. Each database provider has its own outbox table, and the count starts at 0 for each provider in the commit. Within a provider, the Unit of Work numbers events one aggregate at a time, each aggregate's events in the order it raised them. When two rows share a `created_at`, the row with the lower number is claimed first. Every outbox row written for one event (the internal row and one row per external broker) carries the same number. At startup, a sweep rebuilds lost outbox rows from the event store. The sweep numbers the rebuilt rows in event store order.

### When can the claim order differ from commit order?

`created_at` is the time the Unit of Work built the row, just before the commit. One aggregate's events go out in commit order, because a second commit on that aggregate has to load it after the first commit finished. Rows of different aggregates go out in the order their rows were built, which can differ from the order their commits finished.

The claim order can also differ from commit order in these cases:

- A higher-priority message is claimed ahead of an earlier lower-priority one.
- A retried row, or a second worker, publishes events out of order. This does not apply to a category partitioned with `sequential_by`: a later row of a key waits until the key's earlier rows have published (see [below](#outbox-rows-wait-for-their-partition-keys-earlier-rows)).
- `created_at` comes from the clock of the host that wrote the row. If two hosts' clocks disagree, or a clock steps back, a later commit can get an earlier `created_at` and be claimed first.
- On a SQL Server outbox table created before 0.19 and not converted, `created_at` is a `DATETIME`, which rounds to about 3 milliseconds. When two commits write rows in the same rounding step, their rows share a `created_at`. Each commit numbers its events from 0, so the rows of the two commits can interleave. See [SQL Server stores `DateTime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2).

### Rows written before the upgrade

Rows already in the outbox have a NULL `sequence_number`. They are ordered by `created_at` first, like every other row. Among rows with the same `created_at`, a NULL `sequence_number` sorts after every number, on the in-memory adapter and every SQL database.

To place NULLs the same way everywhere, an ascending sort on a nullable column now puts NULLs last on SQLite, MySQL, MariaDB and SQL Server, and a descending sort puts them first. PostgreSQL and the in-memory adapter already did this. The rule applies to every repository query that orders by a nullable field, not only to the outbox. If a query relied on NULLs coming first in an ascending sort on SQLite, MySQL, MariaDB or SQL Server, the query now gets them last.

### Rebuild `ix_outbox_active`

The partial polling index `ix_outbox_active` now covers the claim order: `status`, `priority DESC`, `created_at`, `sequence_number`.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get the new index. A schema you manage yourself, with Alembic or by hand, needs the rebuild below.
- **Existing deployments**: Protean does not change an existing table's indexes. Claims work without the rebuild, but the old index does not cover the new sort. Drop and recreate the index once.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, a 0.19 outbox table also has the sort index `ix_outbox_active_nl`. The statements below leave it out. A generated migration adds it, as [Identifier columns are NOT NULL, and indexes on optional fields gain a sort index](#identifier-columns-are-not-null-and-indexes-on-optional-fields-gain-a-sort-index) describes.

The statements below use the default table name `outbox`.

=== "PostgreSQL"

````
```sql
DROP INDEX IF EXISTS ix_outbox_active;
CREATE INDEX ix_outbox_active
    ON outbox (status, priority DESC, created_at, sequence_number)
    WHERE status IN ('pending', 'failed');
````

On a busy table, use `DROP INDEX CONCURRENTLY` and `CREATE INDEX CONCURRENTLY` to avoid blocking writes. Neither runs inside a transaction block.

```

=== "SQLite"

```

```sql
DROP INDEX IF EXISTS ix_outbox_active;
CREATE INDEX ix_outbox_active
    ON outbox (status, priority DESC, created_at, sequence_number)
    WHERE status IN ('pending', 'failed');
```

```

=== "SQL Server (full index)"

```

Protean builds a full index on SQL Server, without the `WHERE` filter.

```sql
DROP INDEX IF EXISTS ix_outbox_active ON outbox;
CREATE INDEX ix_outbox_active
    ON outbox (status, priority DESC, created_at, sequence_number);
```

```

=== "MySQL / MariaDB (full index)"

```

MySQL and MariaDB have no partial indexes, so Protean builds a full index there.

```sql
DROP INDEX ix_outbox_active ON outbox;
CREATE INDEX ix_outbox_active
    ON outbox (status, priority DESC, created_at, sequence_number);
```

```

---

## Outbox rows wait for their partition key's earlier rows

A handler category that declares
[`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md) gives each outbox row a
partition key. The outbox processor used to claim and publish each row on its
own. If a key's first row failed, its second row could still publish, and the
consumer saw the two events out of commit order.

The claim now groups partitioned rows by target broker, stream category,
partition key and priority lane. A row is claimed only when every earlier row
of its group has been published or discarded, or is claimed in the same call. An earlier
row holds the later ones while it is `pending`, `processing`, `failed` or
`abandoned`. Rows without a partition key are claimed as before.

### Add the `stream_category` column

The outbox table has a new `stream_category` column. The Unit of Work copies
it from the event's `metadata.domain.stream_category` when it writes a row. A
new index, `ix_outbox_hold_back`, backs the lookup of a row's earlier group
rows.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 have the
  column and the index.
- **Existing deployments**: Protean does not change an existing table. Add the
  column before you start 0.19, because every outbox query reads it. Then
  create the index.

The statements below use the default table name `outbox`.

=== "PostgreSQL"

```

```sql
ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
CREATE INDEX ix_outbox_hold_back
    ON outbox (target_broker, stream_category, partition_key, status);
```

On a busy table, use `CREATE INDEX CONCURRENTLY` to avoid blocking writes. It does not run inside a transaction block.

```

=== "SQLite"

```

```sql
ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
CREATE INDEX ix_outbox_hold_back
    ON outbox (target_broker, stream_category, partition_key, status);
```

```

=== "SQL Server"

```

```sql
ALTER TABLE outbox ADD stream_category VARCHAR(255);
CREATE INDEX ix_outbox_hold_back
    ON outbox (target_broker, stream_category, partition_key, status);
```

```

=== "MySQL / MariaDB"

```

```sql
ALTER TABLE outbox ADD COLUMN stream_category VARCHAR(255);
CREATE INDEX ix_outbox_hold_back
    ON outbox (target_broker, stream_category, partition_key, status);
```

```

### Rows already in the outbox

Rows already in the outbox have a NULL `stream_category`. The claim treats
them as rows without a partition key: they are not held, and they do not hold
later rows.

To keep a key in order across the upgrade, fill the column on the rows that
are not yet published. Protean stores each row's metadata pickled, so plain
SQL cannot read the stream category out of it. Run this function once, with
0.19 installed and the server stopped. The function loads and saves rows, so
first [prepare the `target_broker` and `id` columns](#order-of-the-outbox-steps):

```

from protean.utils.outbox import OutboxStatus

UNPUBLISHED = [ OutboxStatus.PENDING.value, OutboxStatus.PROCESSING.value, OutboxStatus.FAILED.value, OutboxStatus.ABANDONED.value, ]

def fill_stream_category(provider: str = "default", page_size: int = 500) -> int: filled = 0 skipped = 0 with domain.domain_context(): repo = domain._get_outbox_repo(provider) while True: rows = ( repo.query.filter( partition_key\_\_isnull=False, stream_category\_\_isnull=True, status\_\_in=UNPUBLISHED, ) .order_by(["created_at", "id"]) .offset(skipped) .limit(page_size) .all() .items ) if not rows: return filled for row in rows: meta = row.metadata_.domain if meta is None or meta.stream_category is None: skipped += 1 continue row.stream_category = meta.stream_category repo.add(row) filled += 1

```

It returns the number of rows it filled. Pass the provider name when the
outbox lives on a provider other than `default`. A row whose metadata has no
stream category is left NULL.

The fill also sets the column on `abandoned` rows, and a filled abandoned row
halts its key as soon as 0.19 starts (see the next section). That includes
every row the key gets after the upgrade. Before you run the fill, list the
abandoned rows that have a partition key, and retry or skip the ones you do not
want to halt their key:

```

SELECT id, partition_key, created_at, last_error FROM outbox WHERE status = 'abandoned' AND partition_key IS NOT NULL;

```

### A partition key can halt

A key whose earliest row is `abandoned` stops: none of its later rows publish
until you retry or skip that row. A key whose earliest row is `failed` waits
until the row's retry is due. When the row runs out of retries it becomes
`abandoned` and the key stops. Other keys, rows without a key, and the other
priority lane keep publishing.

The cleanup job no longer deletes abandoned rows that have a partition key,
since deleting one would let the key's later rows publish out of order.

To restart a halted key, either retry the abandoned row or skip it.
`protean outbox halted` lists the halted keys with the id of each one's abandoned
row. Retrying sends the row again with a fresh retry budget:

```

protean outbox retry <row id> --domain=my_domain

```

Skipping the row marks it `discarded` without sending it. The skipped row's
event is dropped for the row's target broker. The processor can then claim the
key's next row. The row stays in the table, with your reason in `last_error`,
until cleanup deletes it after `abandoned_retention_hours`:

```

protean outbox discard <row id> --reason "payload rejected by the broker" --domain=my_domain

```

Both commands refuse a row that is not `failed` or `abandoned`. See the
[`protean outbox` reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md).

Two outbox methods changed with these commands:

- `Outbox.reset_for_retry()` now also sets `retry_count` back to 0, so a
  retried row gets the full number of attempts again. Code that called it and
  expected the count to carry over now sees 0. A row whose `max_retries` is 0
  gets `max_retries` 1, since the processor never claims a row with no
  attempts left.
- `OutboxRepository.cleanup_old_messages()` now also deletes discarded rows
  older than `abandoned_retention_hours`, and its result has a `discarded`
  count. `total` includes that count.

Do not delete an abandoned row to restart its key. Outbox reconciliation runs
when the server starts and can rebuild a deleted row of a recent event-sourced
aggregate's event as `pending`. The rebuilt row would then publish after the
key's later rows.

---

## Event-sourced commits on an own-connection event store

The memory and Message DB event stores commit each append on their own
connection. A SQL event store with its own `database_uri` does the same. On
such a store, the Unit of Work appends an event-sourced aggregate's events
before it commits the database sessions.

Before, a failure after the append raised `TransactionError`, and the events
stayed in the stream. A retry of the command then applied it a second time.

Two things change for a Unit of Work that appends an event-sourced
aggregate's events to such a store:

1. A failure in a before-commit hook, the outbox save or the database commit
   no longer fails the commit. Protean logs it as `uow.commit_failed`, rolls
   back the sessions, and finishes the commit. `protean outbox reconcile`
   rebuilds the lost outbox rows. The outbox sweep at server startup rebuilds
   them for the `default` provider only. For another provider, run
   `protean outbox reconcile --provider=<name>`.
2. The commit raises `IncorrectUsageError` before it appends the aggregate's
   events when any other database write ran in the same Unit of Work. Such writes include a
   state-based aggregate, a projection and the processed-message marker of an
   `idempotent=True` handler:

```

IncorrectUsageError: Event-sourced aggregate `Order` cannot commit in the same Unit of Work as other database writes: aggregate `Inventory`. The event store commits its append on its own connection, so a failed database commit would keep the events and lose these writes. Commit each change in its own Unit of Work, and connect them with domain events.

```

A SQL event store that shares the `default` provider appends inside the Unit
of Work's transaction. It keeps the earlier behaviour on both points.

### Who is affected

Code that saves an event-sourced aggregate with new events beside a
state-based aggregate, a projection or another database write in one Unit of
Work, on a memory, Message DB or separate SQL event store. Two event-sourced
aggregates still commit together. Move the other write to a handler of the
event-sourced aggregate's event.

A subscriber or projector with `idempotent=True` that processes a command
synchronously is also affected. Its processed-message marker is a database
write. Drop `idempotent=True`, and pass the subscriber's name and the broker
message's id as the command's `idempotency_key`. The
[subscribers guide](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/#idempotent-optional-default-false)
shows the change.

`protean check` reports two of these cases as
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write),
an error that fails the check. The first is a handler method where one run adds
an event-sourced aggregate and a state-based aggregate or a projection. The
second is an idempotent subscriber that processes a command of an event-sourced
aggregate synchronously. The check does not report an idempotent projector.

---

## The processed-message marker stores unsent messages

A subscriber or projector with `idempotent=True` writes a marker for each
message it handles. The marker now also stores the broker messages the
subscriber or projector published while it handled the message. Protean sends
them after the commit and then clears them. When a send fails, the next
delivery sends the stored messages and skips the subscriber or projector.
Before, the next delivery skipped it and the messages were lost.

The `processed_message` table gains a nullable `unsent_messages` column. A
deployment that uses `idempotent=True` needs the column before it runs the new
version. On a database under schema migrations, run these before you deploy:

```

$ protean db migrate -m "store unsent messages on the marker" --domain=my_domain $ protean db upgrade --domain=my_domain

```

On a database without schema migrations, `protean db setup` creates the
`processed_message` table with the column when the table is missing. It leaves
an existing table untouched, so add the column to an existing table yourself:

```

ALTER TABLE processed_message ADD COLUMN unsent_messages JSON;

```

The column is `JSON` on PostgreSQL, SQLite, MySQL and MariaDB, and
`NVARCHAR(max) NULL` on SQL Server, where the statement is
`ALTER TABLE processed_message ADD unsent_messages NVARCHAR(max) NULL`.

Protean stores each message as JSON text. A `datetime` or a `UUID` in a message
comes back as a string, so a message sent again on a redelivery carries the
string.

---

## The outbox and the processed-message marker store a text `id`

`Outbox` and `ProcessedMessage` now declare their own `id`: a `str` that holds
a generated UUID, on every `identity_type`. Its column is `VARCHAR(36)`. Before,
the column followed the domain's `identity_type`, and the `identity_strategy`
generated the value.

`Outbox.target_broker` no longer replaces a NULL with the default broker name.
Loading a row with a NULL `target_broker` raises `ValidationError`. The effect on
the server depends on `outbox.external_brokers`:

- **Not set:** The outbox processor claims rows for every broker. One row with a
  NULL `target_broker` stops the whole batch, and the server publishes none of
  its rows.
- **Set:** Each processor claims only the rows that name its broker. The server
  never publishes a row with a NULL `target_broker`, and the other rows still
  publish.

Loading a row with an `id` longer than 36 characters also raises
`ValidationError`. Such a row stops its whole batch under both settings.

### Who is affected

- **An outbox with rows that have no `target_broker`**, on any domain: Fill them
  before you start 0.19.
- **A domain with `identity_type = "integer"`**: Convert both `id` columns before
  you start 0.19. A new outbox row or marker fails to save until you do.
- **A domain with `identity_type = "uuid"`**: Convert both columns the same way.
  SQLite needs no conversion, because it does not enforce the length of the old
  `CHAR(32)` column.
- **A domain with `identity_type = "string"` and `identity_strategy =
  "function"`**: Give a new `id` to each row whose `id` is longer than 36
  characters. Loading such a row raises `ValidationError`.
- **Any other `string` domain**: The old `VARCHAR(255)` column holds the new ids,
  so it needs no conversion.
- **A database under schema migrations**, on any domain: `protean db migrate`
  writes an `alter_column` operation to `String(length=36)` for each `id` column
  of another type or length, also where no conversion is needed. See
  [schema migrations](#convert-the-id-columns-under-schema-migrations).

The statements below use the default table names. The `processed_message` table
exists only when a subscriber or projector sets `idempotent=True`. Leave out every
statement that names a table your database does not have, or the `_old` copy of
that table, because a script can stop at the first missing table. Stop the
server before you run them.

### Order of the outbox steps

1. Add the [`stream_category`](#add-the-stream_category-column) and
   [`unsent_messages`](#the-processed-message-marker-stores-unsent-messages)
   columns. On MariaDB and SQL Server without schema migrations, also set
   [`null_sort_indexes = false`](#identifier-columns-are-not-null-and-indexes-on-optional-fields-gain-a-sort-index),
   because 0.19 otherwise reads generated columns that the table lacks.
2. [Fill `target_broker`](#fill-target_broker).
3. [Replace each `id` longer than 36 characters](#replace-an-id-longer-than-36-characters).
4. [Convert the `id` columns](#convert-the-id-columns).
5. [Fill `stream_category`](#rows-already-in-the-outbox) on the rows that have a
   partition key.
6. Start 0.19.

### Fill `target_broker`

Run this statement on each database that has an outbox. When `[outbox] broker` is
set, write that name in place of `default`:

```

UPDATE outbox SET target_broker = 'default' WHERE target_broker IS NULL;

```

Run it before you start 0.19. At startup, the server reads the recent events of
the event-sourced aggregates on the `default` database. It adds an outbox row for
each event that has no row for the `[outbox] broker` name. A row with a NULL
`target_broker` does not count, so the server adds a second row and publishes the
event again. The `UPDATE` then fails on the unique index over `message_id` and
`target_broker`.

To repair the table, stop the server, delete one row of each pair, and run the
`UPDATE` again. When `[outbox] broker` is set, write that name in place of
`default` in both statements. They keep the published row of a pair:

```

DELETE FROM outbox WHERE target_broker IS NULL AND message_id IN ( SELECT message_id FROM ( SELECT message_id FROM outbox WHERE target_broker = 'default' AND status = 'published' ) AS named); DELETE FROM outbox WHERE target_broker = 'default' AND message_id IN ( SELECT message_id FROM ( SELECT message_id FROM outbox WHERE target_broker IS NULL ) AS unnamed);

```

### Convert the `id` columns

On a new table, or a table you converted, there is nothing to do. The SQLite
statements copy the `stream_category` and `unsent_messages` columns, so add both
columns first.

=== "PostgreSQL"

```

```sql
ALTER TABLE outbox
    ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
ALTER TABLE processed_message
    ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
```

```

=== "MySQL / MariaDB"

```

```sql
ALTER TABLE outbox MODIFY id VARCHAR(36) NOT NULL;
ALTER TABLE processed_message MODIFY id VARCHAR(36) NOT NULL;
```

```

=== "SQL Server"

```

Find each table's primary key and `UNIQUE` constraint names in `sys.key_constraints`. On an `integer` domain, `id` is an `IDENTITY` column, which cannot change to text, so these statements copy the ids to a new column. SQL Server writes a `uniqueidentifier` in upper case and Protean writes a UUID in lower case, so the `UPDATE` lowers those ids and keeps the case of every other id. Run the statements for `outbox`, then for `processed_message`, in a client that reads `GO`, such as `sqlcmd`:

```sql
ALTER TABLE outbox DROP CONSTRAINT <primary_key_name>;
ALTER TABLE outbox DROP CONSTRAINT <unique_name>;
ALTER TABLE outbox ADD new_id VARCHAR(36);
GO
UPDATE outbox SET new_id = CASE
    WHEN SQL_VARIANT_PROPERTY(id, 'BaseType') = 'uniqueidentifier'
    THEN LOWER(CAST(id AS VARCHAR(36)))
    ELSE CAST(id AS VARCHAR(36)) END;
ALTER TABLE outbox ALTER COLUMN new_id VARCHAR(36) NOT NULL;
ALTER TABLE outbox DROP COLUMN id;
GO
EXEC sp_rename 'outbox.new_id', 'id', 'COLUMN';
GO
ALTER TABLE outbox ADD PRIMARY KEY (id);
ALTER TABLE outbox ADD UNIQUE (id);
```

```

=== "SQLite"

```

SQLite cannot change a column's type, so rebuild both tables.

1. Drop the indexes and rename the tables:

   ```sql
   DROP INDEX IF EXISTS ix_outbox_active;
   DROP INDEX IF EXISTS ix_outbox_active_nl;
   DROP INDEX IF EXISTS ix_outbox_correlation_id;
   DROP INDEX IF EXISTS ix_outbox_correlation_id_nl;
   DROP INDEX IF EXISTS ix_outbox_hold_back;
   DROP INDEX IF EXISTS ix_outbox_hold_back_nl;
   DROP INDEX IF EXISTS uq_outbox_message_id_target_broker;
   DROP INDEX IF EXISTS uq_processed_message_message_id_handler;
   ALTER TABLE outbox RENAME TO outbox_old;
   ALTER TABLE processed_message RENAME TO processed_message_old;
   ```

1. Run `protean db setup`, so Protean creates both tables and their indexes.

1. Copy the rows, and drop the old tables:

   ```sql
   INSERT INTO outbox (
       id, message_id, stream_name, type, data, metadata_, created_at,
       published_at, retry_count, last_processed_at, last_error, status,
       max_retries, next_retry_at, locked_until, locked_by, sequence_number,
       correlation_id, causation_id, partition_key, stream_category, priority,
       target_broker, _version)
   SELECT
       CAST(id AS TEXT), message_id, stream_name, type, data, metadata_, created_at,
       published_at, retry_count, last_processed_at, last_error, status,
       max_retries, next_retry_at, locked_until, locked_by, sequence_number,
       correlation_id, causation_id, partition_key, stream_category, priority,
       target_broker, _version
   FROM outbox_old;
   INSERT INTO processed_message (
       id, message_id, handler, processed_at, unsent_messages, _version)
   SELECT
       CAST(id AS TEXT), message_id, handler, processed_at, unsent_messages, _version
   FROM processed_message_old;
   DROP TABLE outbox_old;
   DROP TABLE processed_message_old;
   ```

```

### Convert the `id` columns under schema migrations

Run steps 2 and 3 of [the outbox steps](#order-of-the-outbox-steps) first,
because an `id` that is too long can stop the migration. Then run
`protean db migrate` and `protean db upgrade`, which add the columns of step 1
and convert `id`. Then run step 5.

On SQL Server, the generated `alter_column` fails on every `identity_type`,
because the primary key depends on `id`. Replace the operation for each table
with the SQL Server statements above. Put each batch in its own
`op.execute(...)` call, without `GO`.

### Replace an `id` longer than 36 characters

Only a domain with `identity_type = "string"` can hold such an id. No other table refers to these ids, so a row can take a new one.

=== "PostgreSQL"

```

```sql
UPDATE outbox SET id = gen_random_uuid()::text WHERE length(id) > 36;
UPDATE processed_message SET id = gen_random_uuid()::text
    WHERE length(id) > 36;
```

```

=== "MySQL / MariaDB"

```

```sql
UPDATE outbox SET id = UUID() WHERE CHAR_LENGTH(id) > 36;
UPDATE processed_message SET id = UUID() WHERE CHAR_LENGTH(id) > 36;
```

```

=== "SQL Server"

```

```sql
UPDATE outbox SET id = LOWER(NEWID()) WHERE LEN(id) > 36;
UPDATE processed_message SET id = LOWER(NEWID()) WHERE LEN(id) > 36;
```

```

=== "SQLite"

```

```sql
UPDATE outbox SET id = lower(hex(randomblob(16))) WHERE length(id) > 36;
UPDATE processed_message SET id = lower(hex(randomblob(16)))
    WHERE length(id) > 36;
```

```

---

## SQL Server stores `DateTime` as `DATETIME2`

On SQL Server, a `DateTime` field used to map to a `DATETIME` column, which
rounds to increments of about 3 milliseconds. Protean writes
microsecond-precision timestamps, so two values written less than 3 ms apart
could read back equal, and a value read back could differ from the one written.

A `DateTime` field now maps to `DATETIME2`, which keeps 100-nanosecond steps.
`Date` fields still map to `DATE`. Other databases are unchanged.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get
  `DATETIME2` columns.
- **Existing deployments**: Protean does not change an existing table, so its
  columns stay `DATETIME` and keep rounding. Convert them.

The column that matters most is the outbox's `created_at`. The outbox processor
claims rows in `created_at` order. So when SQL Server rounds `created_at`, the
processor can publish the events of two commits interleaved
(see [When can the claim order differ from commit order?](#when-can-the-claim-order-differ-from-commit-order)).

### Convert a column

```

ALTER TABLE <table> ALTER COLUMN <column> DATETIME2 NULL;

```

Write `NULL` for an optional field and `NOT NULL` for a required one.
`ALTER COLUMN` sets the column's nullability to what the statement says, and
makes it nullable when the statement says nothing.

SQL Server refuses to alter a column that an index or a constraint uses. Drop
an index with `DROP INDEX <index> ON <table>` and create it again after the
`ALTER`. A `DateTime(unique=True)` field has a `UNIQUE` constraint with a name
SQL Server generated. Find the name in `sys.key_constraints`, drop it with
`ALTER TABLE <table> DROP CONSTRAINT <name>`, and add it back with
`ALTER TABLE <table> ADD UNIQUE (<column>)` after the `ALTER`.

### Convert the outbox

All five outbox timestamps are nullable, and `ix_outbox_active` uses
`created_at`. The statements below use the default table name `outbox`:

```

DROP INDEX IF EXISTS ix_outbox_active ON outbox; ALTER TABLE outbox ALTER COLUMN created_at DATETIME2 NULL; ALTER TABLE outbox ALTER COLUMN published_at DATETIME2 NULL; ALTER TABLE outbox ALTER COLUMN last_processed_at DATETIME2 NULL; ALTER TABLE outbox ALTER COLUMN next_retry_at DATETIME2 NULL; ALTER TABLE outbox ALTER COLUMN locked_until DATETIME2 NULL; CREATE INDEX ix_outbox_active ON outbox (status, priority DESC, created_at, sequence_number);

```

The statements above also do the
[`ix_outbox_active` rebuild](#rebuild-ix_outbox_active) for SQL Server.

Rows already in the table keep the point in time `DATETIME` stored, but they
can read back with different microseconds. `DATETIME` stores steps of 1/300
second, and `DATETIME2` shows them in full, so `.123` reads back as `.123333`.
Code that compares against a timestamp it read before the conversion no longer
finds a match.

The `processed_message` table records the messages each handler has handled.
Its `processed_at` column also stays `DATETIME`. Convert it the same way, with
`ALTER TABLE processed_message ALTER COLUMN processed_at DATETIME2 NULL`. Until
then, the cutoff for removing old records can be off by up to 3 ms.

---

## Elasticsearch maps long string fields to `text`

Elasticsearch refuses a `keyword` value over 32766 bytes. Protean used to map
every string field to `keyword`, so a save of a long `Text` value failed.

Protean now maps a string field with no `max_length`, or a `max_length` over
8191, to `text` with a `wildcard` sub-field named `keyword`. This covers
`Text()`, `String(max_length=None)` and an annotated `str` with no
`max_length`. A field with `choices` and an identifier field keep `keyword`.
Every lookup except `isnull`, and every `order_by`, reads the `keyword`
sub-field.

### Who is affected

- **Elasticsearch deployments with existing indexes**: An index keeps the
  `keyword` mapping it was created with. Elasticsearch cannot change a
  field's type in place. Drop and recreate the index, then reindex the data,
  to get the `text` mapping. Until then, lookups other than `isnull` on such
  a field read `<field>.keyword`, which the old index lacks. They return no
  rows and raise no error. `delete_top` with the field as its sort key
  raises `DatabaseError`.
- **Custom Elasticsearch models written as plain classes, with a `Text`
  field and no `keyword` sub-field**: Lookups other than `isnull`, and sorts, read `<field>.keyword`,
  which such a field lacks. Add a `keyword` sub-field to the field.
- **Custom Elasticsearch models written as plain classes, with a `Text`
  field and a `keyword` sub-field**: `iexact`, `icontains`, `gt`, `gte`, `lt`, `lte` and sorts
  move from the analyzed field to the sub-field. A `keyword` sub-field with
  `ignore_above` holds no value longer than that limit, so these lookups
  never match such a value. Elasticsearch's dynamic mapping sets
  `ignore_above` to 256. Remove `ignore_above`, or use a `wildcard`
  sub-field.

A custom model that subclasses `ElasticsearchModel` reads each field itself,
as before.

See [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

---

## Elasticsearch maps a field with `choices` by its values' type

The Elasticsearch adapter used to map every field with `choices` to `keyword`.
It now maps the field by the type its values share:

| Choices | Mapping |
| --- | --- |
| `int` values, or an Enum whose values are all `int` | `integer`, or `long` when a value needs 64 bits |
| `int` values, one of which needs more than 64 bits | `keyword` |
| `float` values | `float`, or `double` when a value has no exact 32-bit form |
| `bool` values | `boolean` |
| `date` values | `date` |
| `datetime` values | `date`, or `keyword` when a value has a part finer than a millisecond |
| `timedelta` values | `long`, or `keyword` when a value holds more microseconds than 64 bits can |
| `str` values, `time` values, `Decimal` values, values of any other type, or values of mixed types | `keyword` |

This covers `Integer(choices=[1, 2])`, `Integer(choices=Priority)` and
`Status(Priority)` with an `int`-valued Enum `Priority`. A `str` field with
`choices` keeps `keyword`, whatever its `max_length`.

### Who is affected

New indexes need nothing.

- **An Elasticsearch index with an `int`, `float`, `bool`, `date`,
  `datetime` or `timedelta` field that has `choices`**: The index keeps the `keyword`
  mapping it was created with. Elasticsearch cannot change a field's type in
  place. Drop and recreate the index, then reindex the data, to get the new
  mapping.

See [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

---

## Elasticsearch stores a `Decimal` as exact text

The Elasticsearch adapter used to store a `Decimal` as a JSON number, which
kept about 16 significant digits. It now stores the exact value as text, in a
field, a list, a set and a dict. The text has no trailing zeros after the point
and no exponent:

| Value | Stored text |
| --- | --- |
| `Decimal("1.10")` | `1.1` |
| `Decimal("2.0")` | `2` |
| `Decimal("-3.10")` | `-3.1` |
| `Decimal("1E+25")` | `10000000000000000000000000` |
| `Decimal("-0")` | `0` |

Saves, `update_all()` and filters turn a `Decimal`, an `int` or a `float` into
this text. `update_all()` and filters use a `str` as you wrote it, so
`filter(amount="1.50")` misses the stored `1.5`. Pass `Decimal("1.50")` instead.
As before, `update_all()` raises `DatabaseError` for a `Decimal` that is `NaN` or
infinite.

A `Decimal` field, and a list, set or dict of `Decimal`, loads a saved
`Decimal("1.10")` as `Decimal("1.1")`. The two are equal. An untyped `List()`
loads the text `"1.1"` as a `str`. When you load an aggregate, a field with
`choices` holds the choice as you declared it, such as `Decimal("1.50")`.
`only()` returns `Decimal("1.5")` for the same choice.

A value object inside a list, a set, a dict or another value object is stored as
a JSON object. A `Decimal` in that object is stored as the text of `str()`, such
as `1.10` or `1E+25`, and loads as you saved it.

### Who is affected

- **Existing documents with a `Decimal` value**: They hold JSON numbers. They
  load without an error, but some filters miss them. `amount=Decimal("2")` looks
  for `2`, and the old document holds `2.0`. Save these documents again.
- **Existing documents with a `Decimal` identifier**: A document saved for
  `Decimal("1.10")` has the document id `1.10`, and Protean now looks for `1.1`.
  An update or a delete of that aggregate raises `ObjectNotFoundError`. A
  document saved for `Decimal("2")` holds the number `2.0`, so `get()` raises
  `ObjectNotFoundError` too. Write these documents again under the new text.
- **Existing documents with a link to a `Decimal` identifier**: The document of
  an aggregate with `rate = Reference(ExchangeRate)` holds the link as a number
  such as `2.0`. `filter(rate_value=Decimal("2"))` misses it. Save these documents
  again.
- **Code that prints a loaded value**: Format the value with a fixed number of
  places, such as `f"{invoice.amount:.2f}"`.
- **Code that reads `only()` results**: A `Decimal` field in a `Record` is now a
  `Decimal`. It was the stored value, such as a `float`.
- **Untyped `List()` fields that hold a `Decimal`**: A value saved by 0.19 loads
  as a `str`, where it loaded as a `float`. Declare `list[Decimal]` to load a
  `Decimal`.
- **Untyped `Dict()` fields that hold a `Decimal`**: The field now
  [refuses a `Decimal`](#dict-fields-accept-only-json-content) with
  `ValidationError`. Declare `dict[str, Decimal]` to store one.
- **Code outside Protean that reads the index**: It receives text where it
  received a number.
- **`Custom` fields whose type has a `to_dict()` or a `model_dump()` that returns a
  `Decimal`**: The document holds that `Decimal` as text, so the field's validator
  receives a `str` where it received a number. Make the validator accept both. A
  `Decimal` field of a Pydantic model accepts both by default.
- **Custom models that map a `Decimal` field to `Integer()` or `Long()`**:
  Elasticsearch refuses the text of a value with a fraction, such as `1.5`, and
  the save raises `DatabaseError`. Map the field to `Double()` or `Keyword()`,
  and recreate the index.
- **Identifiers with a long text**: A `Decimal` identifier is the document id,
  which Elasticsearch limits to 512 bytes. `Decimal("1E-600")` was a short id and
  is now too long, so the save raises `DatabaseError`.
- **Values with a text over 32766 characters**: In a `Decimal` field, or a list,
  set or dict of `Decimal`, a save and `update_all()` raise `DatabaseError` for a
  value whose text is longer, such as `1E-40000`. A filter raises it for the same
  value. The adapter used to store `1E-40000` as `0.0`. Round a value that small to
  zero before you save it.

Digits already lost cannot be recovered. A value with more than about 16
significant digits was rounded when it was saved. To correct it, save the
value again from its original source.

### Save existing documents again

Upgrade every process that writes to the index first, because a 0.18 process
still writes numbers. Then run this code for each aggregate and projection that
has a `Decimal` value or a link to a `Decimal` identifier. The next section covers
an aggregate whose own identifier is a `Decimal`.

```

# fragment

from protean import current_domain

repository = current_domain.repository_for(Invoice) last_id = "" while True: page = ( repository.query.filter(id\_\_gt=last_id).order_by("id").limit(1000).all() ).items if not page: break for invoice in page: # The assignment marks the aggregate changed, so `add()` writes it. invoice.amount = invoice.amount repository.add(invoice) last_id = page[-1].id

```

The code reads the pages in the order of the identifier, which `Invoice` names
`id`. When yours has another name, such as `invoice_number`, use that name in
`id__gt`, `order_by("id")` and `page[-1].id`. Keep `last_id = ""` for an integer
identifier too, because the index compares every identifier as text.

One assignment is enough, because `add()` writes the whole document. When the
aggregate holds only a link, assign any other field to itself. A child
entity has a document of its own. Assign the child's field to itself in the same
way, and then add the aggregate. Each save advances the aggregate's version. An
aggregate with `fact_events=True` also raises a fact event.

The index keeps its mapping. A list or set whose items the index maps to
`float` still matches about 7 significant digits in `any`, `overlap` and
`contains`. To match every digit, drop and recreate the index, then reindex the
data.

### Move a document with a `Decimal` identifier

Every document saved before the upgrade needs these steps. The examples move each
`ExchangeRate`, whose identifier is `value`. Back up the index first, because
step 3 deletes each old document before it saves the new one.

1. Find the identifiers that are equal as numbers. The index could hold `1.10`
   and `1.1` as two documents, and both now have the text `1.1`.

```

# fragment

from collections import Counter from decimal import Decimal

from elasticsearch.helpers import scan

from protean import current_domain

rates = current_domain.repository_for(ExchangeRate) client = current_domain.databases["default"].get_connection() index = "exchange_rate" # With NAMESPACE_PREFIX = "prod": "prod_exchange_rate"

counts = Counter( Decimal(document["\_id"]) for document in scan(client, index=index) ) repeated = [value for value, count in counts.items() if count > 1] if repeated: raise ValueError(f"Merge these identifiers first: {repeated}")

```

When this code raises, keep one document for each number and delete the
others. Then run it again.
2. When the aggregate has child entities, write the new link into each child
document. This example has the child index `rate_tier`:

```

# fragment

def stored_text(value): text = f"{value:f}" if "." in text: text = text.rstrip("0").rstrip(".") return text if value else "0"

new_links = { document["\_source"]\["value"\]: stored_text(Decimal(document["\_id"])) for document in scan(client, index=index) } for child in scan(client, index="rate_tier"): link = child["\_source"]["exchange_rate_value"] if link in new_links: client.update( index="rate_tier", id=child["\_id"], doc={"exchange_rate_value": new_links[link]}, refresh=True, )

```

The old link kept about 16 significant digits. When two identifiers differ
only after those digits, their children hold the same link. Set the link of
those children by hand.
3. Move each document. Pass every field of your aggregate to the new object.
Read each one with `source.get()`, because 0.18 stored no key for an empty
field.

```

# fragment

for document in scan(client, index=index): source = document["\_source"] if isinstance(source["value"], str): continue # This document already holds the new text. rate = ExchangeRate( value=Decimal(document["\_id"]), label=source.get("label") ) client.delete(index=index, id=document["\_id"], refresh=True) rates.add(rate)

```

The new document starts at version 0.
4. When a child entity has a `Decimal` value of its own, load each aggregate,
assign the child's field to itself, and add the aggregate.

See [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

---

## A database model's `schema_name` names its table

A database model can set `schema_name`, as in
`class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers")`. The
SQL providers already stored rows in that table. Protean now reads the
model's `schema_name` in every other place that names the table.

- **Memory provider**: Rows are kept under `crm_customers`, where they were
kept under `customer`.
- **`has_table()`**: Looks for `crm_customers` on the SQL providers.
- **`protean schema render --indexes`**: The statements name `crm_customers`,
the default index name is `ix_crm_customers_email`, and the output file is
`crm_customers.indexes.<dialect>.sql`. For the `mariadb` dialect, the
renderer reads the model registered for `mysql`.
- **Elasticsearch**: The refresh after `delete_all()` and `delete_top()`
targets the index the delete used. A model that subclasses
`ElasticsearchModel` and declares no inner `Index` takes its index name from
its `schema_name`, or from the aggregate's schema name when the model sets
none. `NAMESPACE_PREFIX` applies to either name. Such a model used to read
and write with no index name.

### Who is affected

- **Projects that applied rendered index DDL for an aggregate whose custom
model sets `schema_name`**: The earlier output named the aggregate's table, which the SQL
providers never created. Render the DDL again and apply it.
- **Elasticsearch models that subclass `ElasticsearchModel` with no inner
`Index`**: Create the named index with `protean db setup`, then reindex the
data into it.

---

## A declared identifier gets a column of its own type

The SQL adapter used to type an identifier column from the domain's
`identity_type`. An `Auto(identifier=True, increment=True)` column was the
exception, and was `INTEGER` on every `identity_type`. A
`String(identifier=True)` field on a `uuid` domain got a UUID column, and an
`Integer(identifier=True)` field on a `string` domain got a `VARCHAR(255)`
column. The first saved only UUID-shaped strings. The second stored its values
as text, so rows sorted and compared as text.

A declared identifier now gets a column of its own type on every
`identity_type`:

| Identifier | Column now |
| --- | --- |
| An annotated `str`, `String`, `Text` or `Status` with `max_length=n` | `VARCHAR(n)`, so `String()` gets `VARCHAR(255)` |
| `String(max_length=None)`, or `Text` or `Status` with no `max_length` | `VARCHAR(255)` |
| `auto()` annotated `str` with no `max_length`, on the `uuid` strategy | `VARCHAR(36)` |
| `Integer` | `INTEGER` |
| `Float`, `Decimal`, `Date`, `DateTime`, `Boolean` | the field's own column type |
| A `uuid.UUID` annotation | UUID |
| A union of several types, such as `Union[int, str]` | `VARCHAR(255)` |
| `Auto` that sets `identity_type` | the column of that `identity_type` |

A UUID column is `CHAR(32)` on SQLite and MySQL, `UUID` on PostgreSQL and
`UNIQUEIDENTIFIER` on SQL Server.

The implicit `id` field, and an `Auto` or `Identifier` field that sets no
`identity_type`, keep the column type the domain's `identity_type` sets. On a
`string` domain, the length of that column depends on the field:

| Identifier on a `string` domain | Column now |
| --- | --- |
| `Auto` or `Identifier` with `max_length=n` | `VARCHAR(n)` |
| The implicit `id`, on the `uuid` strategy | `VARCHAR(36)` |
| `Auto` or `Identifier` with no `max_length`, `default` or `default_factory`, on the `uuid` strategy | `VARCHAR(36)` |
| Any other `Auto` or `Identifier` | `VARCHAR(255)` |

A column that links to an entity, such as a `HasMany` child's
`<parent>_<identifier>` column or a `Reference` column, takes the type of the
identifier it points to. A link to a `Decimal` identifier keeps its precision
and scale. Outside MySQL and MariaDB, a string link column carries no
length.

On an `integer` domain, `Domain.init()` used to refuse an `Auto` field that
sets `identity_type="string"` or `"uuid"`. With `"uuid"`, that field now gets
a UUID column. With `"string"`, it gets the `VARCHAR` length the table
above gives an `Auto` field on a `string` domain.

### Who is affected

New tables need nothing. An existing table needs a conversion when its
identifier column or a link column changes type. The domain's `identity_type`
gave the old column: `VARCHAR(255)` on `string`, `INTEGER` on `integer` and
UUID on `uuid`. Compare it with the column the table above gives. For an
identifier that had `increment=True`, follow
[`Auto(increment=True)` is removed](#autoincrementtrue-is-removed).

- **An `Integer` identifier on a `string` domain**: PostgreSQL refuses to
compare a `VARCHAR` column with an integer, so a lookup fails until you
convert the column. MySQL, MariaDB and SQLite convert the value in a
lookup. Until you convert the column, they still sort and compare its
values as text.
- **A `String` identifier on a `uuid` domain**: The column held only
UUID-shaped strings. Convert the column and rewrite its values in the form
Protean returned on load: lowercase hex digits in groups of 8, 4, 4, 4 and
12, joined with `-`.
- **A `String` identifier on an `integer` domain**: The column held only
numeric strings. Convert it to `VARCHAR(n)`, where `n` is the field's
`max_length`. `String()` sets 255.
- **An `Integer` identifier on a `uuid` domain**: Saves failed before, so the
table holds no rows. Drop it and let Protean create it again.
- **Any other identifier whose column changes type**: Convert the column to
the type in the table above, the same way as `invoice` below.
- **A link to a converted identifier**: Convert the link column to the same
base type as the identifier.

An `INTEGER` column holds values up to 2147483647. When the stored values of
an `Integer` identifier exceed it, the conversion fails. Declare that column
as `BIGINT` in a custom database model, and convert the column to `BIGINT`.

MySQL, MariaDB and SQL Server refuse a `Decimal` identifier with no `precision`
and `scale`, unless a custom database model declares the column's type. See
[A `Decimal` field declares `precision` and `scale` together](#a-decimal-field-declares-precision-and-scale-together).

### Convert the columns

In these examples, `book` has a `String` identifier `isbn` on a `uuid` domain,
and `invoice` has an `Integer` identifier `number` on a `string` domain.

PostgreSQL:

```

ALTER TABLE invoice ALTER COLUMN number TYPE INTEGER USING number::integer; ALTER TABLE book ALTER COLUMN isbn TYPE VARCHAR(255) USING isbn::text;

```

MySQL and MariaDB:

```

ALTER TABLE invoice MODIFY number INTEGER NOT NULL; ALTER TABLE book MODIFY isbn VARCHAR(255) NOT NULL; UPDATE book SET isbn = LOWER(CONCAT_WS('-', SUBSTR(isbn, 1, 8), SUBSTR(isbn, 9, 4), SUBSTR(isbn, 13, 4), SUBSTR(isbn, 17, 4), SUBSTR(isbn, 21, 12)));

```

A link column is nullable. In a MySQL `MODIFY` or a SQL Server `ALTER COLUMN`
for a link column, write `NULL` in place of `NOT NULL`. A PostgreSQL
`ALTER COLUMN ... TYPE` takes no nullability clause.

SQL Server refuses to alter a column that a primary key or `UNIQUE`
constraint uses. For each table, find the constraint names in
`sys.key_constraints`, drop the constraints, and add them back after the
`ALTER`:

```

ALTER TABLE invoice DROP CONSTRAINT \<primary_key_name>; ALTER TABLE invoice DROP CONSTRAINT \<unique_name>; ALTER TABLE invoice ALTER COLUMN number INTEGER NOT NULL; ALTER TABLE invoice ADD PRIMARY KEY (number); ALTER TABLE invoice ADD UNIQUE (number);

ALTER TABLE book DROP CONSTRAINT \<primary_key_name>; ALTER TABLE book DROP CONSTRAINT \<unique_name>; ALTER TABLE book ALTER COLUMN isbn VARCHAR(255) NOT NULL; UPDATE book SET isbn = LOWER(isbn); ALTER TABLE book ADD PRIMARY KEY (isbn); ALTER TABLE book ADD UNIQUE (isbn);

```

SQL Server converts a `UNIQUEIDENTIFIER` to uppercase text, so the `UPDATE`
lowercases it.

SQLite cannot change a column's type. For the `String` identifier, rewrite the
values:

```

UPDATE book SET isbn = lower( substr(isbn, 1, 8) || '-' || substr(isbn, 9, 4) || '-' || substr(isbn, 13, 4) || '-' || substr(isbn, 17, 4) || '-' || substr(isbn, 21, 12));

```

For the `Integer` identifier, rebuild `invoice`, so its values sort as
numbers:

1. Rename the old table:

```

ALTER TABLE invoice RENAME TO invoice_old;

```
2. Run `domain.setup_database()`, so Protean creates `invoice`.
3. Copy the rows, and drop the old table:

```

INSERT INTO invoice (number, customer, \_version) SELECT CAST(number AS INTEGER), customer, \_version FROM invoice_old; DROP TABLE invoice_old;

```

---

## `Auto(increment=True)` is removed

No database assigns a field's value. `Auto()` raises `IncorrectUsageError` when
it gets `increment`, `increment=False` included, and the error names the
replacement. `Auto()` takes keyword arguments only, so `Auto(True)` raises
`TypeError`.

### Change the declaration

`protean upgrade --check` lists a field declared with `Auto(increment=True)` under
`INCREMENT_REMOVED`. The command leaves the declaration unchanged, so change it
by hand.

Write a function that returns the next number, and pass it as the
`default_factory`. The constructor calls the function when it gets no number. A
sequence number is a field on an aggregate with its own identifier:

```

# fragment

# Before

class Invoice(Aggregate): invoice_number: Auto(increment=True)

# After

class Invoice(Aggregate): invoice_number: int = field(default_factory=next_invoice_number, unique=True)

```

An aggregate whose identifier is the number, and whose table has rows, can keep
that identifier:

```

# fragment

# Before

class Ticket(Aggregate): number: Auto(identifier=True, increment=True)

# After

class Ticket(Aggregate): number: int = field(identifier=True, default_factory=next_ticket_number)

```

An event-sourced aggregate, its entities and a value object refuse
`unique=True`, so declare the field without it there. On an event-sourced
aggregate, the identifier can still be the number.
[An event-sourced aggregate cannot declare a unique field](#an-event-sourced-aggregate-cannot-declare-a-unique-field)
has the details.

`_create_new()` calls a function such as `next_invoice_number` only for the
identifier, and leaves any other number `None`. In the factory method of an
event-sourced aggregate, call the function yourself and put the number in the
creation event. Set the field from the event in the `@apply` handler.

The function must return a number higher than every stored one. Read the number
from a source every process shares, such as a database sequence.

The identifier holds its value from construction. Code that tested for a `None`
identifier to find an unsaved object tests `ticket._state.is_new` instead.

### Regenerate the IR and check published events

An IR that 0.18 wrote can hold `"increment": true` on a field. The schema
generators ignore the key. They wrote the field as an integer in 0.18, such as a
`long` in Avro, and write it as a string from 0.19. Regenerate the IR after you
change the declaration, so the generated schemas hold an integer.

On a published event, the change from `Auto` to an `int` annotation is a
breaking change. The IR comparison reports it as `contract_field_type_changed`.

### Who is affected

New tables need nothing. An existing table needs a step in these cases:

- **The `increment` field is the identifier**: Run the statement for your
  database in the next section. SQLite holds a plain `INTEGER` primary key and
  needs no step.
- **The `increment` field is not the identifier**: The column is a plain
  `INTEGER` on every database and needs no step. No SQL database assigned it a
  number, so its rows can hold `NULL`, and a row with `NULL` raises
  `ValidationError` on load under an `int` annotation. Give each of those rows
  a number, or annotate the field `int | None`. A new `unique=True` also needs
  a unique constraint on the column.
- **A custom database model declares an auto-increment key**: The database
  still numbers the row, and Protean no longer copies the number to the object.
  An identifier declared with `default=None` stays `None` after the save. When
  you change a field of that object and `add()` it again, Protean raises
  `ObjectNotFoundError`. Give the identifier
  a `default_factory`, and set `autoincrement=False` on the model's column. Then
  run the statement for your database in the next section.
- **Another table links to the identifier, on a `string` domain**: Convert the
  `VARCHAR` link column to `INTEGER`, as `invoice` in
  [Convert the columns](#convert-the-columns).
- **Another table links to the identifier, on a `uuid` domain**: A save with a
  link value failed, so the column holds only `NULL`. Drop the column and add it
  back as a nullable `INTEGER` column.

### Stop the database from assigning the identifier

In these examples, `ticket` has the identifier `number` and the columns `title`
and `_version`. On a database under schema migrations, write the statements into
a migration by hand with `op.execute()`, and run `protean db upgrade`.

PostgreSQL made the column `SERIAL`. Drop its default:

```

ALTER TABLE ticket ALTER COLUMN number DROP DEFAULT;

```

The sequence `ticket_number_seq` stays, and your function can read it with
`SELECT nextval('ticket_number_seq')`. A row saved with a number from your code
did not advance the sequence. Move the sequence to the highest stored number
before the first read:

```

SELECT setval('ticket_number_seq', (SELECT MAX(number) FROM ticket));

```

MySQL and MariaDB made the column `AUTO_INCREMENT`. Modify the column without
it:

```

ALTER TABLE ticket MODIFY number INTEGER NOT NULL;

```

SQL Server made the column `IDENTITY`, refuses a value the domain supplies for
it, and cannot remove `IDENTITY` with `ALTER COLUMN`. Copy the rows into a table
without it:

1. Rename the old table:

```

EXEC sp_rename 'ticket', 'ticket_old';

```
2. Run `domain.setup_database()`, so Protean creates `ticket`. In a migration,
write the `CREATE TABLE` statement instead.
3. Copy the rows, and drop the old table:

```

INSERT INTO ticket (number, title, \_version) SELECT number, title, \_version FROM ticket_old; DROP TABLE ticket_old;

```

Protean creates no foreign keys. If you added one that references `ticket`,
`sp_rename` leaves it on `ticket_old`, and SQL Server refuses to drop that
table. Drop each such constraint before step 1:

```

ALTER TABLE comment DROP CONSTRAINT \<foreign_key_name>;

```

Add it back after step 3:

```

ALTER TABLE comment ADD CONSTRAINT \<foreign_key_name> FOREIGN KEY (ticket_number) REFERENCES ticket (number);

```

---

## Replace `@computed_field` with `@computed`

A Pydantic `@computed_field` on a domain class raises `IncorrectUsageError`.
`@computed` from `protean.fields` replaces it, and takes the place of
`@property` too.

```

# fragment

# Before

from pydantic import computed_field

class Order(Aggregate): price: Decimal quantity: int

```
@computed_field
@property
def total(self) -> Decimal:
    return self.price * self.quantity
```

# After

from protean.fields import computed

class Order(Aggregate): price: Decimal quantity: int

```
@computed
def total(self) -> Decimal:
    return self.price * self.quantity
```

```

`protean upgrade --check <path>` reports a `@computed_field` as
`OLD_COMPUTED_FIELD`. [Computed fields](https://docs.proteanhq.com/dev/reference/cli/upgrade/#computed-fields) says
which forms it does not report. The command leaves the method unchanged, so
replace each one by hand:

1. On an event, remove `@computed_field` and keep `@property`. An event refuses
   `@computed`. It also refuses a value object that has a `@computed` method, so
   keep `@property` on a value object that an event holds.
2. On any other element, use `@property` when no code needs the value in
   `to_dict()`, in a message or in the database. 0.18 left the value out of
   those three too.
3. Otherwise, use `@computed`, and annotate the return type. `to_dict()` and
   message payloads now include the value.
4. On a SQL database, add the new column with a migration. The column is empty in
   the rows saved earlier, so a query on it misses them until a save writes the
   row. A save writes the aggregate's row when a field of the aggregate or of a
   child was assigned, and a child's row only when a field of that child was
   assigned. To fill the column, compute the value in SQL in the migration, or
   load each aggregate, assign a field to itself and save the aggregate. For the
   column of a child entity, assign a field of each child to itself. Pick a plain
   `str` or number field that has neither `frozen=True` nor `transitions`.
5. Replace each `model_dump()` or `model_dump_json()` call that reads the value.
   In 0.18, both included a `@computed_field`. In 0.19, both leave out a
   `@computed` value and a `@property` value. `to_dict()` includes a `@computed`
   value.

See [Computed fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) for the rules
on the method.

## A key `str` field needs a `max_length`

MySQL and SQL Server refuse a key over a whole string column that has no length,
and MySQL counts four bytes for each character. Protean 0.19 keeps a domain
portable across databases, so it raises for each key `str` field with no
`max_length`:

| Declaration | Error | Write instead |
| --- | --- | --- |
| `code: str = field(unique=True)` | `IncorrectUsageError` at registration | `code: str = field(unique=True, max_length=20)` |
| `sku: str = field(identifier=True)` | `IncorrectUsageError` at registration | `sku: str = field(identifier=True, max_length=13)` |
| `ref: str = auto(identifier=True)` on the `function` strategy | `IncorrectUsageError` at registration | `ref: str = auto(identifier=True, max_length=40)` |
| A `str` field with no `max_length` listed in the `fields` of an `Index` | `IncorrectUsageError` at `Domain.init()` | `name: str = field(max_length=100)` |
| The added `id` on the `function` strategy with the `string` identity type | `ConfigurationError` at `Domain.init()` | `id: str = field(identifier=True, max_length=N, default_factory=...)` |

The rule applies to concrete aggregates, entities and projections, event-sourced
aggregates included. It skips abstract elements, commands and events. The
identifier of a cache-backed projection needs no `max_length` unless it sets
`unique=True` or an `Index` lists it in `fields`. An `auto()` identifier annotated `str` on the `uuid`
strategy needs no `max_length`, in an `Index` or outside one, because its text
is a 36-character UUID. A column in the `include` of an `Index` needs no
`max_length`. A `str` field with `choices` counts as a `str`. When a plain mixin
annotates a `str` field that an `Index` lists, declare the field on the element
with `field(max_length=...)`. `Domain.init()`
checks each field again, so a field annotated with a type alias defined later,
or an identity strategy set after registration, raises there. `String()`,
`Text()`, `Identifier()` and `Auto()` fields stay outside the rule.

On the `function` strategy, set `N` to the longest value your identity function
returns, and pass the function as `default_factory`:

```

# fragment

from uuid import uuid4

def next_customer_id() -> str: return f"CUS-{uuid4().hex[:12]}"

class Customer(Aggregate): id: str = field(identifier=True, max_length=16, default_factory=next_customer_id)

```

### An identifier stored as UUID text holds 36 characters

Protean stores a UUID it generates as text in 36 characters. Each identifier
below with no `max_length` raises `ValidationError` on the `uuid` strategy
when you pass it a value over 36 characters:

- the added `id`, on the `string` identity type
- an `Auto()` or `Identifier()` identifier with no `default` or
  `default_factory`, on the `string` identity type
- an identifier declared `auto()` and annotated `str`, on the `string` and
  `uuid` identity types

An integer counts by the characters of its text, a minus sign included.
`_create_new()` runs the same check. The settings of the domain that holds the
class decide the limit, whichever domain is active. The check also covers a
cache-backed projection, and an element whose custom database model declares a
wider column.

A value that Protean loads from a database, a cache or a snapshot skips the
check. So does a value that an `@apply` handler gives to its own aggregate or to
a child of that aggregate. A projector runs the check when it builds a
projection. When a stored event gives the projection a longer identifier, a
rebuild logs the error, counts the event as skipped and continues. The rebuilt
projection lacks the changes from that event.

When your code passes longer values, declare the identifier with a
`max_length`:

```

# fragment

class Customer(Aggregate): id: str = field(identifier=True, max_length=40, default_factory=next_customer_id)

```

The IR records `max_length: 36` on each identifier Protean sizes to 36, and
`protean ir check` reports a committed `.protean/ir.json` as stale. Regenerate
it with the command in the [upgrade checklist](#upgrade-checklist).
`model_json_schema()` on the class lists no `maxLength` for such an identifier.

### Identifier columns take the identifier's length

A new table stores a generated UUID identity held as text in `VARCHAR(36)`, and
a string identifier with `max_length` in a column of that length. A UUID column
has no such length. A link column on MySQL and MariaDB takes the length of the
string identifier it points to.

The databases limit the `max_length` of an identifier:

- MySQL and MariaDB hold at most 768 characters in a key column. Protean raises
  `IncorrectUsageError` for a longer identifier.
- SQL Server refuses a `VARCHAR` column over 8000 characters. A primary key
  holds at most
  [900 bytes](https://learn.microsoft.com/en-us/sql/sql-server/maximum-capacity-specifications-for-sql-server),
  and SQL Server refuses a longer value when you save it. The key of a
  nonclustered index holds at most 1700 bytes.

An existing `VARCHAR(255)` identifier column keeps working until you migrate.
`protean db check` reports the column as drift when its new length differs
from 255, and `protean db migrate` writes an `alter_column` operation that
changes it to the new length. The new length is 36 for a generated UUID stored
as text, and `n` for a string identifier with `max_length=n`. The same applies
to the MySQL and MariaDB link columns. Any other string identifier stays
`VARCHAR(255)` and shows no drift. Review the generated revision before you
apply it:

1. When every stored identifier fits the new length, keep the operations.
2. When a stored identifier runs longer, delete those operations from the
   revision, and declare the identifier with a `max_length` that fits the
   longest stored value.

On MySQL and MariaDB, check the parents of each new child table too. The link
column of a new table takes 36 characters when the parent's identifier is
generated UUID text with no `max_length`. A child of a parent stored with a
longer identifier fails at insert there. Declare the parent's identifier with a
`max_length` before you create the table.

SQL Server refuses to alter a column that a primary key, a `UNIQUE` constraint
or an index uses. In the revision, drop them before the `alter_column`
operation and add them back after it. Find the constraint names in
`sys.key_constraints`:

```

ALTER TABLE customer DROP CONSTRAINT \<primary_key_name>; ALTER TABLE customer DROP CONSTRAINT \<unique_name>; DROP INDEX \<index_name> ON customer; ALTER TABLE customer ALTER COLUMN id VARCHAR(36) NOT NULL; ALTER TABLE customer ADD PRIMARY KEY (id); ALTER TABLE customer ADD UNIQUE (id); CREATE INDEX \<index_name> ON customer (id);

```

---

## A `Decimal` field declares `precision` and `scale` together

PostgreSQL, MySQL, MariaDB and SQL Server read a column with a precision and no
scale as `NUMERIC(p, 0)`, so a field with only `precision=19` saved `10.55` as `11`
with no error. MySQL, MariaDB and SQL Server also give a `NUMERIC` column with no
precision a scale of 0. Protean 0.19 raises `IncorrectUsageError` for these
declarations:

| Declaration | Where it raises |
| --- | --- |
| A `Decimal` with only `precision` or only `scale` | When Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. The rule covers every element and every database. |
| `precision` or `scale` on a union of several types that holds `Decimal`, such as `Custom(Decimal | int, precision=19, scale=4)` | The same as the row above |
| `precision` or `scale` on a collection of `Decimal`, such as `List(content_type=Decimal, precision=19)` | The same as the row above |
| A `Decimal` with neither, in a column of its own | When Protean builds the table's model on MySQL, MariaDB or SQL Server, unless a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the column's type |
| A union of several types whose column would be `INTEGER` and that holds `Decimal`, such as `Custom(int | Decimal)` | The same as the row above |

Declare both numbers:

```

# fragment

# Before

from protean.fields import Decimal

class Product(Aggregate): price = Decimal(precision=19, required=True)

# After

from decimal import Decimal

from protean.fields import field

class Product(Aggregate): price: Decimal = field(precision=19, scale=4)

```

`protean upgrade` leaves a `Decimal` call with only one of the two unchanged and
reports it. Add the missing number, then run the command again.

Remove both numbers from a union of several types. When the union has a column of
its own, MySQL, MariaDB and SQL Server then refuse it if `Decimal` is its first
type or if the column would be `INTEGER`. For such a union, declare the column's
type in a custom database model.

Remove both numbers from a collection. To limit each item, use a
[shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) that declares both
as the item type:

```

# fragment

type Price = Annotated[Decimal, field(precision=19, scale=4)]

class Product(Aggregate): prices: list[Price]

```

### Who is affected

- **A declaration with one of the two**: Every element is affected, and so is a
  list item, a set item or a dict value. A field passes when it adds the number
  its [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) leaves out.
- **A stored `Decimal` with neither, on MySQL, MariaDB or SQL Server**: The field
  belongs to an aggregate, an entity or a projection that has a table, or to a
  value object that one of them embeds. Each field of an embedded value object has
  a column of its own. A value object inside another value object is stored whole
  in one column, so its fields raise no error. An event-sourced aggregate and its
  entities have no table, so their fields raise no error. PostgreSQL stores a
  value with neither number exactly, and the declaration still works there.
- **A value object class from `value_object_from_entity()`**: A `Decimal`
  field of the class declares neither number, even when the entity's field declares
  both. When a stored element on MySQL, MariaDB or SQL Server embeds the class,
  write the value object by hand and declare both.

The field of a command or an event, and a collection item, need neither.

### Choose the two numbers

`NUMERIC(19, 0)` holds 19 digits before the point, and `NUMERIC(19, 4)` holds 15.
Choose a `precision` that leaves room for the longest whole part you store.

Protean also checks both numbers when it loads a stored event. An event whose
value has more digits than the declaration allows fails to load with
`DeserializationError`. On an event, choose numbers that cover the events already
stored.

### Convert the column

Protean does not change an existing table. These statements change the `price`
column of a `product` table to 15 digits before the point and 4 after it. Check
the stored values against both limits first:

- **Digits before the point**: The column of an old `Decimal(precision=19)` holds
  19 of them, and a bare `NUMERIC` column on SQL Server holds 18. The statement
  fails when a stored value has more than 15. Raise the precision to fit, as in
  `NUMERIC(23, 4)`.
- **Digits after the point**: On PostgreSQL, the column of an old `Decimal(scale=4)`
  keeps every digit. The statement rounds `1.123456789` to `1.1235` and raises no
  error. Raise the scale to keep the digits.

=== "PostgreSQL"

```

```sql
ALTER TABLE product ALTER COLUMN price TYPE NUMERIC(19, 4);
```

```

=== "MySQL and MariaDB"

```

```sql
ALTER TABLE product MODIFY price DECIMAL(19, 4) NOT NULL;
```

```

=== "SQL Server"

```

```sql
ALTER TABLE product ALTER COLUMN price NUMERIC(19, 4) NOT NULL;
```

```

On MySQL, MariaDB and SQL Server, the statement also sets the column's
nullability. Write `NULL` in place of `NOT NULL` for an optional field. On MySQL and
MariaDB, `MODIFY` also drops the column's `DEFAULT`, so repeat the `DEFAULT` in the
statement. SQL Server refuses to alter a column that a primary key, a `UNIQUE`
constraint or an index uses, so drop them first and create them again afterwards.

Digits that the database already rounded cannot be recovered from the column.
Restore them from another record of the value, such as a stored event.

### Regenerate the IR

On a `Decimal` field, the new number changes the IR, and `protean ir diff` reports
a breaking `field_type_changed`. The IR entry of a list, set or dict field holds
no `precision` or `scale` for its items. When the items use a shared type, the new
number changes that type's entry in `shared_types`, and `protean ir diff` reports
no breaking change for the collection field.

Regenerate `.protean/ir.json` with the command in the
[upgrade checklist](#upgrade-checklist).

---

## SQLite stores a `Decimal` as exact text

SQLite stored a `Decimal` in a `NUMERIC` column, which holds a fraction as a
float. A float keeps about 15 digits, so a saved `123456789012345.1234` loaded
with other last digits. A new table now stores the exact value as text, and the
column sorts and compares by number. A
[custom model](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#sqlalchemy-model) that declares the
column's type keeps that type. See
[Decimals on SQLite](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#decimals).

### Who is affected

- **Existing tables with a `Decimal` field**: The column stays `NUMERIC` until you
  convert it. Loads and filters still work. A value with more digits than a float
  holds is still rounded, and an `exact` or `in` filter can miss it. SQLite no
  longer uses a [partial index](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) whose condition
  compares a `Decimal`, so a filter that used the index reads the whole table.
- **Code that prints a loaded value**: A field with `scale=4` loaded a saved
  `10.50` as `Decimal("10.5000")`. It now loads `Decimal("10.50")` from a new
  table and `Decimal("10.5")` from a `NUMERIC` column. The three are equal.
  Format the value with a fixed number of places, such as
  `f"{invoice.total:.2f}"`.
- **Code that filters by `iexact`, `contains`, `icontains`, `startswith` or
  `endswith`**: These lookups search the stored text. A `NUMERIC` column holds a
  saved `10.50` as `10.5`, and a text column holds `10.50`. When you save `10.50`
  to a text column, `total__iexact="10.5"` and `total__endswith=".5"` do not find
  the row. A converted row holds `10.5`, and both find it. To find a number, use
  `total=Decimal("10.5")`.
- **Raw SQL that reads a `Decimal` column**: On a text column, a query returns
  text such as `"10.50"`. `total < 100` compares numbers. A function result such
  as `coalesce(total, 0)` is text, and SQLite sorts text after every number, so
  `coalesce(total, 0) < 100` finds no row that has a total. Name the collation to
  compare the result as a number:
  `coalesce(total, '0') COLLATE protean_decimal < '100'`.
- **Tools outside Protean that open the database**: They can read the column.
  Sorting by it or comparing it with a value raises an error, and so do
  [some writes](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#other-tools).
- **Aggregates with many rows that sort by a `Decimal`**: A sort without an index
  takes longer. Declare an [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) on the field.

### Convert the column

When the database is not under schema migrations,
[adopt them](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#adopt-migrations-on-an-existing-database)
first. Leave each `Decimal` column as it is, because these steps convert it.

1. Stop every process that uses the database, and copy the database file.
2. Write the migration. It changes each `Decimal` column to text with the
   collation `protean_decimal`. A column whose type a custom model declares gets
   the declared type:

```

protean db migrate -m "store exact decimals" --domain=my_domain

```
3. Apply it:

```

protean db upgrade --domain=my_domain

```
4. Start the application on Protean 0.19.

The conversion writes the value that Protean loads from the `NUMERIC` column. It
cannot restore digits that the float lost: a saved `123456789012345.125` becomes
`123456789012345.12`. To correct such a value, save it again from its original
source.

The migration also rebuilds each partial index that an `Index` declares when its
condition compares a converted `Decimal`, because the condition must now compare
text. When you wrote the index in raw SQL with `Index.from_sql`, do two things
before you write the migration:

- Quote the number: `WHERE total > '5.5'`. SQLite does not use the index for a
Protean filter when the number is unquoted.
- [Give the index a `name=`](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#write-a-changed-raw-index-by-hand).
The migration does not rebuild an unnamed raw index, so its condition still
compares a number.

---

## A free-form list is a `JSON` column on PostgreSQL

A free-form list is a list field that declares no item type: `List()`,
`list`, `list[Any]` or `list[dict[str, Any]]`, with or without `| None`. The
PostgreSQL adapter used to store it in a `VARCHAR[]` or `TEXT[]` column. The
column turned every item into text, so `[1, 2]` read back as `['1', '2']` and
`[True]` as `['true']`. A list that mixed types, or held dicts, failed at
save. The adapter now stores a free-form list in a `JSON` column. A string, a
number, a boolean, `None`, a list or a dict reads back with its own type. A
`Decimal`, `date` or `datetime` item reads back as a string. An item that JSON
cannot hold, such as a `UUID` or `float("nan")`, fails at save. A list that
declares its item type, such as `list[str]` or `List(content_type=Integer())`,
keeps its `ARRAY` column.

The `any`, `overlap` and `contains` lookups now raise `NotImplementedError` on
a free-form list, on every adapter. Before, each adapter compared the items in
its own way. SQLite raised `AttributeError` for `any` and `overlap`, and ran
`contains` as a substring match on the stored text. On a list that declares
its item type, the memory, PostgreSQL and Elasticsearch adapters keep these
lookups.

A `JSON` column on PostgreSQL has no equality or ordering operator. On a
free-form list, `exact` with a collection and `in` with a list of collections
now raise `NotImplementedError` on PostgreSQL. The comparison lookups, every
text lookup except `contains`, and `order_by` raise a database error. A
free-form list with `unique=True` or in an `Index` fails `setup_database()` on
PostgreSQL, because PostgreSQL cannot index a `JSON` column.

A list field with a default, such as `list[Any] | None = None`, set to `None`
is now saved as SQL `NULL` wherever the adapter stores the list as JSON:
PostgreSQL, SQLite, MySQL and MariaDB. The `isnull=True` lookup finds these
rows. A list field with no default takes a NOT NULL column, so `None` is
saved as the JSON value `null` there. On SQLite, MySQL and MariaDB, a row
saved earlier holds the JSON value `null` instead, and `isnull=True` does not
find it.

### Who is affected

- **A PostgreSQL table with a free-form list column**: The table keeps its
array column until you convert it. Protean still reads the column, and a
save raises `TransactionError` caused by a `DatatypeMismatch` error.
- **A filter with `any`, `overlap` or `contains` on a free-form list**: The
filter raises `NotImplementedError` on every adapter.
- **A filter or sort on a free-form list on PostgreSQL**: `exact` with a
collection and `in` with a list of collections raise `NotImplementedError`.
Comparisons and `order_by` raise a database error.
- **A free-form list with `unique=True` or in an `Index` on PostgreSQL**:
Creating the table fails, and so does converting the column.
- **An `isnull=True` filter on a list saved as `None` on SQLite, MySQL or
MariaDB**: Rows saved before the upgrade do not match.

### How to migrate

Convert each free-form list column on PostgreSQL to `json`:

```

ALTER TABLE <table> ALTER COLUMN <column> TYPE json USING to_json(<column>);

```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call that changes the column type to `postgresql.JSON`.
PostgreSQL cannot cast an array to `json` on its own, so the generated
migration fails. Add
`postgresql_using="to_json(<column>)"` to the call before you run
`protean db upgrade`.

A converted row keeps the text items the array held, so `['1', '2']` stays a
list of strings. Rows saved after the conversion keep their item types.

PostgreSQL rebuilds each index on the column during `ALTER COLUMN TYPE`, and
`json` has no B-tree operator class. Drop each index on the column, including
the one `unique=True` creates, before you convert it.

When a filter uses `any`, `overlap` or `contains` on the field, or the field
needs `unique=True` or an `Index`, declare the item type the list holds, such
as `list[str]`. The field then keeps its `ARRAY` column on PostgreSQL, and
needs no conversion.

On SQLite, MySQL and MariaDB, set the column to SQL `NULL` in each row that
holds the JSON value `null`, so that `isnull=True` finds the row.

---

## Enum and UUID fields store their values in typed columns

An Enum field holds the Enum member, and a `uuid.UUID` field holds a `UUID`
object. Protean stores the member's value and the UUID, and loads them back as
the member and a `UUID` object.

The SQL adapter used to give an Enum field and a `uuid.UUID` field that is not
an identifier the column of a `str` field. On PostgreSQL, it gave a
`VARCHAR[]` column to every `list[X | None]`, `list[time]` and
`list[timedelta]` field and to every list field whose item type has `choices`.
It gave every set field a `VARCHAR` column. Each now gets a column of the type
it stores:

| Field | Column now |
| --- | --- |
| An Enum whose values are all `str` | the column of a `str` field, unchanged |
| An Enum whose values are all `int` | `INTEGER` |
| A `uuid.UUID` field | UUID |
| `list[E]` on PostgreSQL, with an Enum `E` whose values are all `int` | `INTEGER[]` |
| `list[time]` on PostgreSQL | `TIME WITHOUT TIME ZONE[]` |
| `list[timedelta]` on PostgreSQL | `INTERVAL[]` |
| `list[X | None]`, `set[X]` or `set[X | None]` on PostgreSQL | the column of `list[X]`, such as `INTEGER[]` for `list[int | None]` |
| A list or set on PostgreSQL whose item type has `choices` that share one value type | the column of a list with the same item type and no `choices`, such as `INTEGER[]` for `int` choices |

An item type gets `choices` from:

- **A [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types)**:
  `list[Size]` with `type Size = Annotated[int, field(choices=[2, 10])]`
- **A field function**: `List(content_type=Integer(choices=[2, 10]))`
- **A `Status` field**: `List(content_type=Status(Stage))`, with an Enum `Stage`
- **A `Literal`**: `List(content_type=Literal[2, 10] | None)`. A `type`
  statement can name the `Literal`, and a union can join several.

A UUID column is `CHAR(32)` on SQLite, MySQL and MariaDB, `UUID` on PostgreSQL
and `UNIQUEIDENTIFIER` on SQL Server. A `list[uuid.UUID]` field keeps its
`VARCHAR[]` column on PostgreSQL.

The Elasticsearch adapter maps an Enum field with `int` values to `integer`.
It used to map the field to `keyword`.

A text lookup (`iexact`, `contains`, `icontains`, `startswith` or `endswith`)
on a `uuid.UUID` field that is not an identifier now raises
`NotImplementedError` on every adapter. Filter the field with `exact` or `in`.

### Who is affected

New tables and new indexes need nothing. An existing table keeps its old
columns, and an existing index keeps its old mapping.

- **A `uuid.UUID` field that is not an identifier**: Convert its column to
  the UUID column type.
- **An Enum field with `int` values**: Convert its column to `INTEGER`.
- **A `list[E]` field with an `int`-valued Enum `E`, on PostgreSQL**: Convert
  its column to `INTEGER[]`.
- **A `list[time]` or `list[timedelta]` field on PostgreSQL**: Convert its
  column to `TIME[]` or `INTERVAL[]`.
- **A `list[X | None]` field on PostgreSQL**: Convert its column to the column
  of `list[X]`. When `X` is `str`, `bytes`, `uuid.UUID` or an Enum with `str`
  values, the column stays `VARCHAR[]` and needs no conversion.
- **A `set[X]` or `set[X | None]` field on PostgreSQL**: Convert its column to
  the column of `list[X]`.
- **A list field on PostgreSQL whose item type has `choices`**: Convert its
  column to the column of a list with the same item type and no `choices`. When
  the choices are `str`, `bytes`, `uuid.UUID` or members of an Enum with `str`
  values, the column stays `VARCHAR[]` and needs no conversion. It also stays
  `VARCHAR[]` when the choices mix value types, as in
  `List(content_type=Literal[2, "a"] | None)` or a `Status` over an Enum with
  `int` and `str` values.
- **An Elasticsearch index with an Enum field that has `int` values**: Drop
  and recreate the index, then reindex the data.
- **A filter with a text lookup on a `uuid.UUID` field**: Replace the lookup
  with `exact` or `in`.

### Convert the columns

In these examples, `shipment` has a `uuid.UUID` field `tracking_ref` and an
Enum field `priority` whose values are `int`.

PostgreSQL:

```

ALTER TABLE shipment ALTER COLUMN tracking_ref TYPE uuid USING tracking_ref::uuid; ALTER TABLE shipment ALTER COLUMN priority TYPE INTEGER USING priority::integer;

```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each changed column. On PostgreSQL, add
`postgresql_using="tracking_ref::uuid"` or
`postgresql_using="priority::integer"` to the call before you run
`protean db upgrade`.

The UUID column on SQLite, MySQL and MariaDB holds 32 lowercase hex digits
with no `-`. Rewrite each stored UUID in that form when you convert the
column.

### Convert a list or set column on PostgreSQL

In these examples, `shift` has these fields on PostgreSQL: `headcounts` is a
`list[int | None]`, `breaks` is a `list[timedelta | None]`, `checkins` is a
`list[datetime | None]` and `badges` is a `set[int | None] | None`. A
`list[time]` field takes the statement for `time` items, and a `list[timedelta]`
field takes the statement for `timedelta` items. An item type with `choices`
takes the statements of the same item type without `choices`.

1. Stop every process that writes to the table.
2. Convert the column with the statement for its item type.
3. Start the application on Protean 0.19.

An `int` item converts with a cast:

```

ALTER TABLE shift ALTER COLUMN headcounts TYPE integer[] USING headcounts::integer[];

```

An Enum item with `int` values takes the same cast. For the other item types,
replace `integer[]` with the new column type:

| Item type | Column type |
| --- | --- |
| `float` | `float[]` |
| `bool` | `boolean[]` |
| `date` | `date[]` |
| `time` | `time[]` |
| `Decimal` | `numeric[]` |
| A value object | `json[]` |

An `INTEGER[]` column holds items up to 2147483647. The cast fails on a larger
stored item, and so does a later save. For larger items, declare the column as
`ARRAY(BigInteger)` in a
[custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md), and
replace `integer[]` with `bigint[]` in the statement.

The `time[]` column has no UTC offset. The conversion drops the offset of each
stored `time` item. A `list[time | None]` field that an element class declares
[refuses an item with an offset](#time-fields-refuse-a-utc-offset).

The column can hold a `timedelta` item in two text forms. Protean 0.18 stored
PostgreSQL interval text, such as `-1 days +23:00:00` for minus one hour. A
build of 0.19 from before its release could store ISO 8601 text, such as
`-PT1H`. PostgreSQL refuses to cast a negative duration in the ISO 8601 form to
`interval`. This temporary function converts both forms. Run both statements in
one database session:

```

CREATE FUNCTION pg_temp.durations(varchar[]) RETURNS interval[] LANGUAGE sql STRICT AS $$ SELECT coalesce(array_agg( CASE WHEN x LIKE '-P%' THEN -(substr(x, 2)::interval) ELSE x::interval END ORDER BY o), '{}') FROM unnest($1) WITH ORDINALITY u(x, o) $$; ALTER TABLE shift ALTER COLUMN breaks TYPE interval[] USING pg_temp.durations(breaks);

```

A `datetime` item was stored with its own UTC offset, and a direct cast to
`timestamp[]` drops the offset. This form converts each item to UTC and reads
an item with no offset as UTC. Run the statements in one database session:

```

SET TIME ZONE 'UTC'; ALTER TABLE shift ALTER COLUMN checkins TYPE timestamp[] USING checkins::timestamptz\[\]::timestamp[]; RESET TIME ZONE;

```

Protean 0.18 gave a set field a `VARCHAR` column. Convert that column to
`VARCHAR[]` first:

```

ALTER TABLE shift ALTER COLUMN badges TYPE varchar[] USING badges::varchar[];

```

A set of `str`, `bytes`, `uuid.UUID` or `str`-valued Enum items needs no other
statement. For any other item type, convert the `VARCHAR[]` column with the
statement for a list of that item type.

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each of these columns, except a set of `str`,
`bytes`, `uuid.UUID` or `str`-valued Enum items. Add the cast to the call, such
as `postgresql_using="headcounts::integer[]"`. Run the `CREATE FUNCTION` or
`SET TIME ZONE` statement with `op.execute(...)` before the call, and the
`RESET TIME ZONE` statement after it. For a set column, cast twice, as in
`postgresql_using="badges::varchar[]::integer[]"`.

Alembic does not detect the change from `VARCHAR` to `VARCHAR[]`, so
`protean db check` does not report those set columns either. Run the
`ALTER TABLE` statement to `varchar[]` with `op.execute(...)` in a
[migration you write by hand](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#know-what-autogenerate-cannot-do).

Until you convert a `VARCHAR[]` column whose type changes:

- **`float` and `Decimal` items**: Every load and save of the field fails with
  `Unknown PG numeric type: 1015`, including an empty list and `NULL`.
- **Enum items with `int` values**: The item fails to load. An item of an Enum
  that is also a subclass of `int`, such as an `IntEnum`, loads unless its
  `choices` come from a `Status` or a `Literal`.
- **Value object items**: The item fails to load.
- **Items of a `List()` whose `content_type` is a `Status`**: Every item fails to
  load, except a `datetime` item.
- **Items of a `List()` whose `content_type` gets its `choices` from a
  `Literal`**: Every item fails to load, except `None` and one kind of
  `datetime`. A `datetime` item loads when its choice has a UTC offset and the
  `content_type` has no `| None`. Two kinds of item also fail to load from the
  converted column: a member of an Enum that is not a subclass of `int`, and a
  `datetime` with no UTC offset.
- **`timedelta` items**: The item fails to load when its interval text has a
  negative day count and a time, such as `-1 days +23:00:00`.
- **`time` items**: An item stored with a UTC offset, such as `09:30:00+00` or
  `09:30:00+05:30`, fails to load in a field that
  [refuses an offset](#time-fields-refuse-a-utc-offset). A `time` field without
  that rule loads `09:30:00+05:30` with its offset. It refuses an offset with no
  minutes, such as `09:30:00+00`.
- **`datetime` items**: A new item is stored as UTC text with no offset, and
  loads UTC-aware. An item whose `choices` come from a `Literal` follows the
  `Literal` rule above.
- **Filters**: `exact`, `contains`, `overlap` and `any` fail with
  `operator does not exist`, for every item type.

Until you convert the `VARCHAR` column of a set field, a set that Protean 0.19
saves does not load back equal. A `set[str]` field loads the single characters
of the stored text and raises no error. A set of `float` or `Decimal` items
fails to load and save with `Unknown PG numeric type: 1043`.

---

## Time, timedelta and set fields get columns of their own type

The SQL adapter used to give a `time`, `timedelta` or `set[T]` field the column
of a `str` field. The Elasticsearch adapter used to map each of them to
`keyword`. Each field now gets a type of its own, except a `time` field on
Elasticsearch, which keeps `keyword`:

| Field | Database | Old type | Type now | Values in rows saved by 0.18 |
| --- | --- | --- | --- | --- |
| `time` | PostgreSQL | `VARCHAR` | `TIME WITHOUT TIME ZONE` | Yes, as text such as `09:00:00.0005` |
| `time` | MySQL, MariaDB | `TEXT` | `TIME(6)` | Yes, as text such as `09:00:00.000500` |
| `time` | SQL Server | `VARCHAR(max)` | `TIME` | Yes, as text with no fraction of a second, such as `09:00:00` |
| `time` | SQLite | `VARCHAR` | `TIME` | None, every save failed |
| `time` | Elasticsearch | `keyword` | `keyword` | None, every save failed |
| `timedelta` | PostgreSQL | `VARCHAR` | `INTERVAL` | Yes, as text such as `-1 days +23:00:00` |
| `timedelta` | MySQL, MariaDB | `TEXT` | `DATETIME(6)`, holding the offset from 1970-01-01 | Yes, as text such as `-01:00:00` |
| `timedelta` | SQL Server | `VARCHAR(max)` | `DATETIME2`, holding the offset from 1970-01-01 | None, every save failed |
| `timedelta` | SQLite | `VARCHAR` | `DATETIME`, holding the offset from 1970-01-01 | None, every save failed |
| `timedelta` | Elasticsearch | `keyword` | `long`, holding the number of microseconds | None, every save failed |
| `set[T]` | MySQL, MariaDB | `TEXT` | `JSON`, which is `LONGTEXT` on MariaDB | Yes, for a set of one item, as text such as `urgent`. An empty set and a set of two or more items failed to save |
| `set[T]` | SQL Server | `VARCHAR(max)` | `NVARCHAR(max)`, holding JSON | None, every save failed |
| `set[T]` | SQLite | `VARCHAR` | `JSON` | None, every save failed |
| `set[T]` | Elasticsearch | `keyword` | `text` with a `wildcard` sub-field named `keyword` for `str`, `uuid.UUID`, `str`-valued Enum or `str` choice items, and dynamic for other items | None, every save failed |

For a set, a `list[time]` or a `list[timedelta]` on PostgreSQL, see
[Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).

### Who is affected

New tables and new indexes need nothing. An existing table keeps its old
columns, and an existing index keeps its old mapping. Convert each column that
this list names before the upgraded application saves to it.

- **A `time` or `timedelta` column on PostgreSQL, MySQL or MariaDB**: Convert
  the column and its values.
- **A set column on MySQL or MariaDB**: Convert the column and its one-item
  sets.
- **A `time` column on SQL Server**: Change the column's type. SQL Server
  converts the stored text.
- **A `timedelta` or set column on SQL Server**: Change the column's type. The
  column holds only `NULL`.
- **SQLite**: Convert nothing. The old columns hold the new values. Under
  schema migrations, follow the SQLite step in
  [Schema migrations](#migrate-time-timedelta-and-set-columns).
- **An Elasticsearch index with a `timedelta` or set field**: Recreate the index
  and reindex the data. An index whose only such field is a `time` needs
  nothing.

Until you convert the column:

- **`time` on PostgreSQL**: A filter fails with `operator does not exist`. A
  value stored with an offset fails to load in a field that
  [refuses an offset](#time-fields-refuse-a-utc-offset).
- **`timedelta` on PostgreSQL**: A filter fails with `operator does not exist`.
  A value with a negative day count and a time, such as `-1 days +23:00:00`,
  fails to load.
- **`time` on MySQL and MariaDB**: Every load of a stored value fails with
  `AttributeError`. A save succeeds, and the value it saved fails to load.
- **`timedelta` on MySQL and MariaDB**: Every load of a stored value fails with
  `TypeError`. A save succeeds, and the value it saved fails to load.
- **A set on MySQL and MariaDB**: A one-item set that 0.18 saved fails to load,
  unless the text of its item is `null` or a JSON array. Such a set can load as a
  wrong value, with no error: `{'["a"]'}` loads as `{'a'}`, and `{'null'}` loads
  as `None`. A save succeeds and loads. The set `UPDATE` below then corrupts the
  row, with no error.
- **`timedelta` on SQL Server**: A save succeeds, and the value it saved fails
  to load with `TypeError`.
- **`timedelta` on Elasticsearch**: A range filter and a sort compare the
  microseconds as text. They return wrong results and raise no error.

### Convert the columns

In these examples, `slot` has three optional fields: `opens` is a `time`,
`length` is a `timedelta` and `tags` is a `set[str]`. The column of a value
object's field, such as `window_opens`, takes the same statements.

1. Stop every process that writes to the table or index.
2. Follow the part below for your database.
3. Start the application on Protean 0.19.

A `time` column has no UTC offset. On PostgreSQL, the conversion drops the
offset of each stored `time`. To keep the offsets,
[copy them first](#convert-a-postgresql-column-that-holds-time-text). On MySQL,
MariaDB and SQL Server, 0.18 dropped the offset when it saved the value.

#### PostgreSQL

```

ALTER TABLE slot ALTER COLUMN opens TYPE time USING opens::time; ALTER TABLE slot ALTER COLUMN length TYPE interval USING length::interval;

```

#### MySQL and MariaDB

These statements convert the text that PyMySQL saved. mysqlclient saved some
values as other text. For rows saved through mysqlclient, look at the stored
text and write an `UPDATE` that matches it.

Write `NOT NULL` in place of `NULL` in each `MODIFY` for a required field.

Convert a `time` column with one statement:

```

ALTER TABLE slot MODIFY opens TIME(6) NULL;

```

A `timedelta` column needs an `UPDATE` before its type changes. The type change
alone reads the text as a date. It turns `12:10:05` into `2012-10-05` and raises
no error.

1970-01-01 plus each duration must fall in the years 1 to 9999. Clear or change
any other duration first, because the statements fail on it.

The text of a negative `timedelta` depends on the PyMySQL version that saved
it. PyMySQL 1.2.1 and newer write minus 30 minutes as `-00:30:00`. PyMySQL 1.2.0
and older write it as `-1:30:00`, where the sign covers only the hours. The
wrong statement gives a wrong duration and raises no error.

When PyMySQL 1.2.1 or newer saved every row, or no duration is negative, run
this statement:

```

UPDATE slot SET length = TIMESTAMPADD(MICROSECOND, IF(length LIKE '-%', -1, 1) * ( ABS(CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED)) * 3600000000 + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000 + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000), '1970-01-01') WHERE length NOT LIKE '% %';

```

When PyMySQL 1.2.0 or older saved every row, run this statement:

```

UPDATE slot SET length = TIMESTAMPADD(MICROSECOND, CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED) * 3600000000 + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000 + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000, '1970-01-01') WHERE length NOT LIKE '% %';

```

When both older and newer versions saved rows:

1. Run the second statement with `AND length LIKE '-_:%'` added at its end. Only
   the older versions write a negative duration with a one-digit hour.
2. List the values that both forms can hold, such as `-11:30:00`:

```

SELECT id, length FROM slot WHERE length REGEXP '^-[1-9][0-9]+:' AND length NOT LIKE '%:00:00';

```
3. Find in your application's history which version saved each listed row. Run
the second statement on the rows of the older versions, with their `id`
values added to the `WHERE`.
4. Run the first statement.

Each `timedelta` `UPDATE` above skips a value that is already converted. Then
change the type of the column:

```

ALTER TABLE slot MODIFY length DATETIME(6) NULL;

```

For a set column, 0.18 stored a set of one item as the text of the item. MySQL
refuses to change an indexed column to `JSON`, so drop an index on the column
first. Write each text as a JSON array, then change the type:

```

UPDATE slot SET tags = JSON_ARRAY(tags) WHERE tags IS NOT NULL; ALTER TABLE slot MODIFY tags JSON NULL;

```

Run the `UPDATE` once, and before Protean 0.19 saves a set to the column. It puts
an array that is already there inside another array. It converts a set of `str`,
`Decimal`, `UUID`, `date` or `time` items. For these item types, change the
`UPDATE`:

- **`int`**: Replace `JSON_ARRAY(tags)` with `CONCAT('[', tags, ']')`.
- **`bool`**: Replace `JSON_ARRAY(tags)` with
  `IF(tags = '1', '[true]', '[false]')`.
- **`datetime`**: Replace `JSON_ARRAY(tags)` with
  `JSON_ARRAY(CONCAT(REPLACE(tags, ' ', 'T'), '+00:00'))`. 0.18 stored the item
  with no UTC offset, and the statement reads it as UTC. 0.18 dropped the offset
  of an aware item and kept its local time. If the application saved items with
  an offset other than UTC, write that offset in place of `+00:00`.
- **`bytes`**: Replace `JSON_ARRAY(tags)` with
  `JSON_ARRAY(REPLACE(TO_BASE64(tags), '\n', ''))`.
- **An Enum**: 0.18 stored the member's name, such as `Color.RED`, or its value,
  such as `red`. Run one `UPDATE` for each member and match both forms, as in
  `UPDATE slot SET colors = '["red"]' WHERE colors IN ('Color.RED', 'red')`. For
  a member whose value is the number 1, write `'[1]'`.
- **`float`**: Keep the `UPDATE`. Then save each row again.
- **`timedelta`**: Keep the `UPDATE` for a row that PyMySQL 1.2.1 or newer saved.
  For a row that PyMySQL 1.2.0 or older saved, use this statement. It writes an
  ISO 8601 duration, and `waits` is a `set[timedelta]` field:

```

UPDATE slot JOIN ( SELECT id, CAST(SUBSTRING_INDEX(waits, ':', 1) AS SIGNED) * 3600 + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(waits, ':', 2), ':', -1) AS SIGNED) * 60 + CAST(SUBSTRING_INDEX(waits, ':', -1) AS DECIMAL(8, 6)) AS seconds FROM slot WHERE waits IS NOT NULL ) AS old USING (id) SET waits = JSON_ARRAY(CONCAT(IF(seconds < 0, '-', ''), 'P', ABS(seconds) DIV 86400, 'DT', ABS(seconds) MOD 86400, 'S'));

```

When both saved rows, choose the rows of each statement by their `id`. Then
save each row again.
- **A value object**: 0.18 stored text such as `Money object ({'amount': 1})`.
Run one `UPDATE` for each stored text. Write its fields as JSON, twice, as in
`'[{"amount": 1}, {"amount": 1}]'`. Then save each row again.
- **Text with a character outside ASCII, on MariaDB**: Write the item twice, as
in `JSON_ARRAY(tags, tags)`. Then save each row again. The step applies to a
`str` item and to an Enum value.

The step "save each row again" writes the JSON text that 0.19 writes. Until then,
the set loads, and an `exact` or `in` filter does not find it. An item written
twice loads as one item, and makes the stored text differ from the text the save
writes. Run this script on Protean 0.19 after the type change, with the name of
your field in place of `waits`:

```

# fragment

with domain.domain_context(): repository = domain.repository_for(Slot) for slot in repository.query.filter(waits\_\_isnull=False).limit(None): slot.waits = set(slot.waits) repository.add(slot)

```

#### SQL Server

```

ALTER TABLE slot ALTER COLUMN opens TIME NULL; ALTER TABLE slot ALTER COLUMN length DATETIME2 NULL; ALTER TABLE slot ALTER COLUMN tags NVARCHAR(max) NULL;

```

Write `NOT NULL` for a required field. When an index or a constraint uses the
column, drop it first, as in [Convert a column](#convert-a-column).

#### Schema migrations

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each `time` and `timedelta` column whose type
changes. Edit the migration before you run `protean db upgrade`:

- **PostgreSQL**: Add `postgresql_using="opens::time"` or
  `postgresql_using="length::interval"` to the call. For a set column, see
  [Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).
- **MySQL and MariaDB**: The migration also has a call for each set column. Run
  each `UPDATE` with `op.execute(...)` before the call. An `ALTER TABLE` commits
  the statements before it, so a migration that fails keeps their changes. Before
  you run a failed migration again, remove each set `UPDATE` that already ran.
- **SQL Server**: The migration has no call for a set column. Run the
  `ALTER TABLE` statement of that column with `op.execute(...)`.
- **SQLite**: The migration also has a call for each set column. Run it before
  Protean 0.19 saves a `time` or a `timedelta`, while the columns hold only
  `NULL`. When 0.19 has saved one, remove the calls for the `time` and
  `timedelta` columns from this migration and from each later one. The calls
  replace `09:30:00` with the number 9, and the row then fails to load.

#### Elasticsearch

Elasticsearch cannot change a field's type in place. In these commands, the
index is `slot` and the server is `localhost:9200`.

1. When an earlier attempt stopped before it deleted `slot`, delete the
   `slot-copy` it left. Then create `slot-copy` with `dynamic` set to `false`, so
   that it stores each document and guesses no field types. With guessed types,
   text such as `2026-01-01` makes a field a `date`, and other text then fails to
   copy:

```

curl -X PUT "localhost:9200/slot-copy" \
-H "Content-Type: application/json" \
-d '{"mappings": {"dynamic": false}}'

```

Copy the index:

```

curl -X POST "localhost:9200/\_reindex?refresh=true" \
-H "Content-Type: application/json" \
-d '{"source": {"index": "slot"}, "dest": {"index": "slot-copy"}}'

```
2. Check that `failures` is empty in the response. Check that both indexes give
the same `count`:

```

curl "localhost:9200/slot/\_count" curl "localhost:9200/slot-copy/\_count"

```

Then delete the index:

```

curl -X DELETE "localhost:9200/slot"

```
3. Create the index with its new mapping:

```

protean db setup

```

Check that the index exists and that each `timedelta` field has the type
`long`. Without the index, the next step creates one with guessed types:

```

curl "localhost:9200/slot/\_mapping"

```
4. Copy the data back:

```

curl -X POST "localhost:9200/\_reindex?refresh=true" \
-H "Content-Type: application/json" \
-d '{"source": {"index": "slot-copy"}, "dest": {"index": "slot"}}'

```
5. Check `failures` and compare the two counts again, as in step 2. Then delete
the copy:

```

curl -X DELETE "localhost:9200/slot-copy"

```

---

## `bytes` fields get a binary column

The SQL adapter used to give a `bytes` field the column of a `str` field. It now
gives the field the binary column of the database:

| Database | Column before | Column now |
| --- | --- | --- |
| PostgreSQL | `VARCHAR` | `BYTEA` |
| SQLite | `VARCHAR` | `BLOB` |
| MySQL and MariaDB | `TEXT` | `LONGBLOB` |
| SQL Server | `VARCHAR(max)` | `VARBINARY(max)` |

A `bytes` identifier had a `VARCHAR(255)` column on every database. A link to an
element with a `bytes` identifier had a `VARCHAR(255)` column on MySQL and
MariaDB. On the other databases the link had the "Column before" type.

The change covers a `bytes | None` field, a `bytes` field with `choices`, a
`bytes` field of an embedded value object and a link to an element with a `bytes`
identifier. A list, set or dict of `bytes` and a `Custom(bytes)` field get no
binary column. Protean 0.19 stores their values as base64 text.

MySQL, MariaDB and SQL Server cannot use the new column as a key. On these
databases Protean raises `IncorrectUsageError` when it builds the model for an
aggregate, entity or projection with a `bytes` identifier, a unique `bytes` field
or an `Index` over a `bytes` field. The error names the field and the class.
Protean accepts all three when a
[custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md)
declares a sized column for the field, such as `VARBINARY(64)`. PostgreSQL and
SQLite accept all three. `field(identifier=True)` refuses a `bytes` annotation on
[every database](#an-identifier-declared-with-field-follows-the-identifier-rules).

### Who is affected

- **A table with a `bytes` field on PostgreSQL, MySQL, MariaDB or SQL Server**:
Convert the column before you deploy.
- **A link to an element with a `bytes` identifier on PostgreSQL, MySQL, MariaDB
or SQL Server**: Convert the link column, such as `vault_key`, with the
statements for a `bytes` field. The link column becomes `LONGBLOB` or
`VARBINARY(max)` even when a custom database model declares a sized column for
the identifier.
- **A table with a `bytes` field on SQLite**: No statement is needed. The old
column already holds the bytes, and the field loads and filters as before.
`protean db check` reports the column as changed.
- **A `bytes` identifier on MySQL, MariaDB or SQL Server**: Use a `str`
identifier with a `max_length`, or a generated identifier. To keep the `bytes`
identifier, declare a sized column for it in a custom database model.

A unique `bytes` field and an `Index` over a `bytes` field failed on MySQL,
MariaDB and SQL Server in Protean 0.18 too.

### Convert the columns

In these examples, `attachment` has a required `bytes` field `content`. Stop
every process that writes to the table before you convert it.

#### PostgreSQL

The old column holds each value as hex text, such as `\x00ff`. Protean 0.18
loaded that text as the value. When the application then saved the aggregate, the
column got the hex text of the hex text, such as `\x5c7830306666`. Restore those
rows first. Run this statement again until it reports `UPDATE 0`:

```

UPDATE attachment SET content = convert_from(content::bytea, 'UTF8') WHERE content ~ '^\\x5c78((3[0-9]|6[1-6]){2})\*$';

```

The statement also changes a value that your application saved as `\x` followed
by an even number of lowercase hex digits, such as the bytes `b"\\x00ff"`. When
your application saves such values, compare the rows with their source first.

Then convert the column:

```

ALTER TABLE attachment ALTER COLUMN content TYPE bytea USING content::bytea;

```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for the column. Run the `UPDATE` statement first. Then
add `postgresql_using="content::bytea"` to the call, and run
`protean db upgrade`.

#### MySQL and MariaDB

Both databases refuse bytes that are not valid UTF-8 in a `TEXT` column, so the
old column holds only UTF-8 values. This statement keeps them. Write `NULL` in
place of `NOT NULL` for an optional field:

```

ALTER TABLE attachment MODIFY content LONGBLOB NOT NULL;

```

#### SQL Server

Protean 0.18 stored the bytes of a new aggregate unchanged. It loaded each byte
above `0x7F` as other bytes, so a later save of the aggregate stored changed
bytes: `b"\x00\xff"` became `b"\x00\xc3\xbf"`. No statement can tell a changed
value from an unchanged one. A row whose `_version` is 0 was never saved again.
For every other row with a byte above `0x7F`, compare the value with its source
or a backup, and correct it.

SQL Server refuses to alter the column to `VARBINARY(max)` directly. Copy the
values through a new column, and run each statement as its own batch. Leave out
the third statement for an optional field. When an index or a constraint covers
the column, drop it before `DROP COLUMN`:

```

ALTER TABLE attachment ADD content_new VARBINARY(max) NULL; GO UPDATE attachment SET content_new = CONVERT(VARBINARY(max), content); GO ALTER TABLE attachment ALTER COLUMN content_new VARBINARY(max) NOT NULL; GO ALTER TABLE attachment DROP COLUMN content; GO EXEC sp_rename 'attachment.content_new', 'content', 'COLUMN'; GO

```

On SQL Server, replace the generated `alter_column(...)` call with these
statements, each in its own `op.execute(...)` call and without `GO`.

---

## `contains` on a list field takes a list

On a list or set field that declares its item type, such as
`tags: list[str]`, `contains` now takes a list. It matches a row whose field
holds every item in the given list. PostgreSQL already gave `contains` this
meaning.

The other adapters used to read `contains` on a list differently. The memory
adapter tested one item, so `tags__contains="a"` matched `["a", "b"]` and
`tags__contains=["a"]` matched nothing. Elasticsearch ran a substring match on
one item. SQLite, MySQL, MariaDB and SQL Server ran a substring match on the
list's JSON text, so `tags__contains="a"` also matched `["cat"]`.

On every adapter, `contains` on a list or set field now raises
`IncorrectUsageError` for these values:

- a value that is not a list, a tuple or an `F` column reference, such as
  `tags__contains="a"`
- an empty list
- a list that holds a list, a tuple, a set or a dict
- a list that holds `None`, which only the memory adapter matched. Filter
  missing values with `isnull`.

SQLite, MySQL, MariaDB and SQL Server store a list or set as JSON text and
cannot compare its items. On these databases, `contains`, `any` and `overlap`
on a list or set field now raise `NotImplementedError`. On SQLite, `any` and
`overlap` raised `AttributeError` before.

`contains` on a string field keeps its substring match on every adapter. A
list, tuple or set value on a string field now raises `IncorrectUsageError`.

On Elasticsearch, a list or set field now maps to `text` with a `wildcard`
sub-field named `keyword` when its items are `str`, `uuid.UUID`, members of an
Enum whose values are all `str`, or `str` choices. Elasticsearch used to choose
the mapping of such a list field from the first item it stored. Protean 0.18
mapped a set field to `keyword`. `contains` reads the sub-field and matches an
item of any length.

### Who is affected

- **A filter that passes one item to `contains` on a list or set field**: The
  filter raises `IncorrectUsageError`.
- **A filter that passes a list to `contains` on a string field**: The filter
  raises `IncorrectUsageError`.
- **A filter with `contains`, `any` or `overlap` on a list or set field on
  SQLite, MySQL, MariaDB or SQL Server**: The filter raises
  `NotImplementedError`.
- **An existing Elasticsearch index with an item longer than 256 characters in
  a list field that now maps to `text`**: The index keeps its dynamic mapping,
  whose `keyword` sub-field holds no item longer than 256 characters. `contains`
  misses such an item until you drop, recreate and reindex the index.
- **An existing Elasticsearch index whose first stored item in such a field was
  date-shaped, such as `"2026-01-01"`**: The field keeps its `date` mapping
  until you drop, recreate and reindex the index. Until then, `contains`
  matches nothing, and a save of an item that is not a date raises
  `DatabaseError`.
- **An existing Elasticsearch index that has no mapping for such a field**: The
  index has stored no item in the field, and Elasticsearch still chooses the
  mapping from the first one. A date-shaped first item gives the field the
  `date` mapping, with the results above. Drop, recreate and reindex the index
  before you save an item.
- **An Elasticsearch index that 0.18 created, with such a set field**: The field
  keeps its `keyword` mapping, which has no sub-field. `contains` matches nothing
  until you drop, recreate and reindex the index.
- **A filter with `any`, `overlap`, `gt`, `gte`, `lt` or `lte` on an
  Elasticsearch field that had the `date` mapping**: On the new index, these
  lookups compare the given value with the single words of an item and raise no
  error. `any=["2026-01-01"]` and `overlap=["2026-01-01"]` match nothing. With
  `["2026-01-01"]` and `["2026-03-03"]` stored, `gt="2026-02-01"` used to match
  the second and now matches neither. `lt="2026-02-01"` used to match the first
  and now matches both.
- **An `order_by` on an Elasticsearch list or set field that now maps to
  `text`**: On the new index, `order_by` raises `DatabaseError`, even when the
  index holds no document. It used to sort a field with the `date` mapping. When
  a list field had no stored item, the filter returned its rows unsorted.

### How to migrate

To match one item, pass a one-item list to `contains`:

```

# fragment

# Before

repository.query.filter(tags\_\_contains="urgent")

# After

repository.query.filter(tags\_\_contains=["urgent"])

```

To filter a list or set field by item, use the memory, PostgreSQL or
Elasticsearch adapter.

To give an existing Elasticsearch index the new mapping, follow the
[Elasticsearch reindex steps](#reindex-an-elasticsearch-index). In step 3, check
that the field has the type `text` and a `keyword` sub-field of the type
`wildcard`.

To match a date-shaped item on the new index, use
`tags__contains=["2026-01-01"]` in place of `any`. In place of `overlap`, combine
one `contains` filter per item with `Q` and `|`.

To keep `gt`, `gte`, `lt`, `lte` or `order_by` on a field of ISO 8601 dates, map
the field to `Keyword()` in a
[custom model](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#custom-elasticsearch-model)
before you reindex. In step 3, check that the field has the type `keyword`. All
of these lookups, and `any`, `overlap` and `contains`, then compare whole items.

---

## `exact` and `in` on a list or set field compare the whole collection

On a list or set field, such as `tags: list[str]`, `exact` and `in` now compare
the whole collection. `exact` takes one collection, and `in` takes a list of
collections. A list compares the order of its items and
repeated items. A set compares neither. An empty collection matches an empty
one, and never matches `None`.

SQLite, MariaDB and SQL Server compare the stored JSON text. On these
databases, a list of dicts does not match when the keys of a dict are in
another order, and `[1, 2]` does not match a stored `[1.0, 2.0]`. On these
databases and on MySQL, `Decimal("10.5")` does not match a stored
`Decimal("10.50")`. The guide gives
[more examples](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#filtering-criteria).

The adapters used to read these filters in different ways:

- MySQL found no row for `tags=["a", "b"]`, and none for a filter by a whole
  `Dict` value.
- Elasticsearch matched one item, so `tags="a"` matched `["a", "b"]`.
- Each other adapter found no row for `tags="a"`, or raised a database error.
- On some adapters, a list field filtered by an equal tuple found no row. A set
  field filtered by the same items in another order found no row either.
- SQL Server ignored case for `in` on a list, set or `Dict` field. It now
  compares case.
- On SQLite, MySQL and MariaDB, a negated `exact` or `in`, such as
  `exclude(settings={"k": 1})`, returned the rows that hold `None` in a `Dict`
  field or a required optional list field. It now leaves them out, as the memory
  adapter does.

On every adapter, `exact` and `in` on a list or set field now raise
`IncorrectUsageError` for a single item, such as `tags="a"` or
`tags__in=["a", "b"]`.

Two databases cannot compare every collection, and now raise
`NotImplementedError`:

- Elasticsearch raises for `exact` and `in` on every list or set field, for any
  value except a single item.
- PostgreSQL raises for `in`, and for `exact` with any value except `None`, on a
  field it stores as `JSON`. Examples are a `Dict`, a list of dicts, a list of
  value objects, and a list with no item type. A filter by a collection or a
  dict raised a database error before. A single item on a list field raises
  `IncorrectUsageError`, as on every adapter.

### Who is affected

- **A filter that passes one item to `exact` or `in` on a list or set field**:
  The filter raises `IncorrectUsageError`.
- **A filter by a whole collection or `None` with `exact` or `in` on a list or
  set field on Elasticsearch**: The filter raises `NotImplementedError`.
- **An aggregate on Elasticsearch with a `unique=True` list or set field**:
  Creating the aggregate raises `NotImplementedError` when the list holds items,
  or when the set field holds any set, an empty one included. Updating such an
  aggregate with the `update` method of a query or a DAO raises the same error.
  The uniqueness check filters by the whole value.
- **A filter with `in` on a list, set or `Dict` field on SQL Server**: The
  filter no longer matches text that differs only in case.
- **Code that catches a database error from `exact` or `in` on a `JSON` column
  on PostgreSQL**: The filter raises `NotImplementedError`.

### How to migrate

On the memory, PostgreSQL and Elasticsearch adapters, pass a one-item list to
`contains` to match one item. Use `overlap` to match at least one of several
items. Both lookups need a field whose items are single values of a declared
type, such as `list[str]`:

```

# fragment

# Before

repository.query.filter(tags="urgent") repository.query.filter(tags\_\_in=["urgent", "overdue"])

# After

repository.query.filter(tags\_\_contains=["urgent"]) repository.query.filter(tags\_\_overlap=["urgent", "overdue"])

```

On Elasticsearch, `overlap` can miss a text item, such as `"Urgent"` or
`"in-progress"`. To match such items, combine one `contains` filter per item
with `Q` and `|`. See
[Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

SQLite, MySQL, MariaDB and SQL Server raise `NotImplementedError` for `contains`
and `overlap` on a list or set field. On these databases, load the aggregates and
compare the items in Python.

On Elasticsearch, use `isnull` to match a missing value. To compare the whole
collection, load the matching aggregates and compare the field in Python.

---

## Optional value objects get nullable columns

The SQL adapter stores each field of a value object in its own column. It
used to set each column's nullability from the inner field alone. So a
required field of an optional value object got a NOT NULL column, and saving
the aggregate with no value object raised `IntegrityError`:

```

# fragment

class Money(ValueObject): amount = Float(required=True) currency = String(max_length=3)

class Order(Aggregate): customer = String(required=True) discount = ValueObjectField(Money)

```

On SQLite, the error read:

```

sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) NOT NULL constraint failed: order.discount_amount

```

A column is now NOT NULL only when the value object field and the inner
field are both required, and the value object field's annotation does not accept
`None`. The rule holds for aggregates, entities and projections. A value object nested in another value object is stored in one
column, and that column is nullable when any `ValueObject` field above it is
optional. The value object's own validation still rejects a `Money` with no
`amount`.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get
  nullable columns for the fields of an optional value object.
- **Existing deployments**: Protean does not change an existing table, so its
  columns stay NOT NULL. Saving the aggregate with no value object still
  raises `IntegrityError`. Generate a migration, review it, and apply it. A
  project with no `migrations/` folder runs `protean db init` first, as
  [Adopt migrations on an existing database](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#adopt-migrations-on-an-existing-database)
  shows:

```

protean db migrate -m "make optional value object columns nullable" protean db upgrade

```

Alembic autogenerate detects a change in a column's nullability, so the
generated migration alters each affected column.

---

## A value object field takes only a value object

An aggregate, an entity or a projection accepted a value object's column names
as keywords and attributes. `Order(shipping_address_city="Pune")` built the
`Address`, and `order.shipping_address_city` read its `city`.

A column name now raises `ValidationError` as a keyword or an assignment. The
error says which object to pass:

```

# fragment

Order(shipping_address_city="Pune")

# ValidationError: {'shipping_address_city': ['Pass shipping_address=Address(...) instead']}

```

Reading `order.shipping_address_city` raises `AttributeError`. Pass and read
the value object instead:

```

# fragment

# Before

order = Order(shipping_address_city="Pune") city = order.shipping_address_city

# After

order = Order(shipping_address=Address(city="Pune")) city = order.shipping_address.city

```

To change one inner field, assign a new value object, as in
`order.shipping_address = Address(city="Mumbai")`. A dict of the value object's
fields [also raises](#a-constructor-refuses-a-dict-where-an-object-is-expected).

The column names stay in the database. A repository filter names the
attribute by its path, as in `filter(shipping_address__city="Pune")`. See
[Queries and indexes take domain names](#queries-and-indexes-take-domain-names).
The generated
`filter_<children>()` and `get_one_from_<children>()` methods on an aggregate
match child attributes, so a column name there now raises `AttributeError`.
Pass the whole value object, as in
`order.get_one_from_lines(return_address=Address(city="Pune"))`.

These rules apply to both `ValueObject(Address)` and an annotated value
object:

- `Domain.init()` raises `IncorrectUsageError` when two fields store a column
  with the same name. The check covers a declared field, an internal field
  such as `_version`, a column of another value object field, and two inner
  fields of one value object that share a `referenced_as` name. Rename one of
  the fields, or give the inner fields distinct `referenced_as` names.
- An `Index` that names the value object field raises `IncorrectUsageError`
  at `Domain.init()`. The message lists the paths to name instead.
- Saving a subclass of the declared value object raises
  `IncorrectUsageError` when the subclass adds fields, because the added
  fields have no column. Assign the declared class, or declare the field with
  the subclass.

A value object declared by annotation, as in
`shipping_address: Address | None = None`, is now stored in one column per
inner field, the same as `ValueObject(Address)`. The SQL adapters used to store
it pickled in one column. The Elasticsearch adapter used to store it under one
`shipping_address` key, and now stores keys such as `shipping_address_city`.

The new storage changes these behaviours of an annotated value object:

- With `field(unique=True)`, the repository checks before each save that no other
  record holds the same value. `ValueObject(Email, unique=True)` gets the same
  check, and now rejects a second record with the same value.
  [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint)
  states when a SQL database enforces the uniqueness too.
- A query must name an attribute by its path, as in
  `filter(shipping_address__city="Pune")`. `filter()`, `order_by()` and
  `only()` raise `KeyError` for the field name `shipping_address`.
- A value object whose type accepts `None`, such as `Address | None`, loads as
  `None` when every one of its columns is empty. A saved `Address()` with
  every field `None` used to load as that `Address()`, and now loads as
  `None`. A type that refuses `None`, such as `Address`, still loads the
  `Address()`.
- **New deployments**: Nothing to do.
- **Existing SQL deployments**: Move the data from each pickled column into
  the new columns:

  1. Run `protean db migrate -m "store annotated value objects in columns"`.
     The generated revision adds the new columns and drops the pickled
     column.
  2. Edit the revision. Add each new column as nullable, copy the data,
     set `NOT NULL` on each column that the generated revision declares
     NOT NULL, and then drop the pickled column. The pickled column holds a Python pickle, so copy
     in Python: read each row, unpickle the value object, and write its
     fields to the new columns.
  3. Run `protean db upgrade`.
- **Existing Elasticsearch deployments**: Reindex each index that holds an
  annotated value object. Move each field under the old `shipping_address`
  key to its own key, such as `shipping_address_city`.

`protean upgrade` rewrites the `ValueObject(Address)` declaration. Change each
keyword and attribute use by hand, as the example shows.

---

## Replace a unique dict field in an existing table

[A dict field cannot be unique](#a-dict-field-cannot-be-unique) in 0.19. An
existing table keeps the `UNIQUE` constraint or the unique index on the dict's
column until you migrate it.

- **New deployments**: Nothing to do.
- **`unique=True` removed, and the dict field kept**: Run
  `protean db migrate -m "drop the unique constraint"`, review the revision, and
  run `protean db upgrade`. The generated revision drops the constraint or the
  index, and the dict's column keeps its values.
- **Dict field replaced by a value object**: Copy the stored values before the
  upgrade drops the dict's column, as the steps below show.
- **Custom database model with a unique `JSONB` column on PostgreSQL**: Remove
  `unique=True` from the field, and keep it on the model's column, as in
  `opens = sa.Column(JSONB, unique=True)`. PostgreSQL then still refuses an equal
  dict, and the save raises `TransactionError`. The table needs no migration.

A project with no `migrations/` folder runs `protean db init` first, as
[Adopt migrations on an existing database](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#adopt-migrations-on-an-existing-database)
shows.

These steps replace `opens: dict[str, int] = field(unique=True)` on a `Shop`
aggregate with `opens: Hours = field(unique=True)`. `Hours` is a value object
with the required fields `mon: int` and `tue: int`.

1. Find the rows whose dict lacks one of the keys, and add the key. Then find the
   rows that share the same `mon` and `tue` values, and change `mon` or `tue` in
   all but one. The old constraint accepts such rows when their dicts differ in
   another key, such as `wed`. On SQLite it also accepts them when only the order
   of the keys differs.
2. Run `protean db migrate -m "replace the unique dict"`. The generated revision
   adds the new columns and drops the dict's column in one step, which loses the
   stored values.
3. Edit `upgrade()` in the revision. Add each new column as nullable, copy the
   values, set `NOT NULL` on each column that the generated revision declares NOT
   NULL, drop the dict's column, and add a unique constraint over the new columns:

```

# fragment

def upgrade() -> None: with op.batch_alter_table("shop") as batch_op: batch_op.add_column(sa.Column("opens_mon", sa.Integer(), nullable=True)) batch_op.add_column(sa.Column("opens_tue", sa.Integer(), nullable=True))

```
   shop = sa.table(
       "shop",
       sa.column("id"),
       sa.column("opens", sa.JSON),
       sa.column("opens_mon"),
       sa.column("opens_tue"),
   )
   connection = op.get_bind()
   for row in connection.execute(sa.select(shop.c.id, shop.c.opens)).all():
       if row.opens is not None:
           connection.execute(
               shop.update()
               .where(shop.c.id == row.id)
               .values(opens_mon=row.opens["mon"], opens_tue=row.opens["tue"])
           )

   naming = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}
   with op.batch_alter_table("shop", naming_convention=naming) as batch_op:
       batch_op.alter_column(
           "opens_mon", existing_type=sa.Integer(), nullable=False
       )
       batch_op.alter_column(
           "opens_tue", existing_type=sa.Integer(), nullable=False
       )
       batch_op.drop_constraint("shop_opens_key", type_="unique")
       batch_op.drop_column("opens")
       batch_op.create_unique_constraint(
           "shop_opens_mon_opens_tue_key", ["opens_mon", "opens_tue"]
       )
```

````

For an optional value object, such as `opens: Hours | None`, leave out the two
`alter_column()` calls. Keep every other change that the generated revision
makes to the table.
4. Run `protean db upgrade`.

---

## A unique value object gets a database constraint

When a value object has two or more fields that are not `@computed`, a field with
`unique=True` that holds it gets a `UNIQUE` constraint over their columns on every
SQL database. When every field is `@computed`, there is no constraint, and the
repository check alone applies. A value object with one field that is not
`@computed` gets a unique column. A
[custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that
declares this one column without renaming it must set `unique=True` on it. With
the constraint, two saves that run at the same time can no longer store the same
value. The database refuses the second, and the save raises `TransactionError`. A
duplicate that the repository finds first still raises `ValidationError`.

`domain.init()` raises `IncorrectUsageError`, on every database, when a field of
the unique value object that is not `@computed`:

- accepts `None`
- holds another value object, a dict, a list or a set
- is annotated `str` with no `max_length`, or with a class whose `serializer`
returns `str`

[`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) states the whole rule. To pass the
check, change the value object:

- Make each of these fields required, as in `number: str = field(max_length=15)`.
- Replace a field whose `serializer` returns `str` with a `str` field that has a
`max_length`.
- When a field must stay optional or hold a collection, move the fields that
identify the value into a value object of their own, and set `unique=True` on
that one.

MySQL, MariaDB and SQL Server cannot index a column with no bounded length. On
these databases, Protean raises `IncorrectUsageError` when it generates such a
column for a field of the unique value object:

- a `bytes` field
- a `Text` or `Identifier` field with no `max_length`
- a `String` field with `max_length=None`
- an Enum field with `str` values

On MySQL and MariaDB, Protean also raises it when
[the widths of the columns](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#string-columns-used-as-keys)
add up to more than 3072 bytes. To fix either error, declare a bounded type that
fits the key for the column in a custom database model, or move the field out of the
unique value object.

Then add the constraint to each existing table. A project with no `migrations/`
folder runs `protean db init` first, as
[Adopt migrations on an existing database](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#adopt-migrations-on-an-existing-database)
shows.

- **New deployments**: Nothing to do.
- **Existing SQL tables, annotated field**: In 0.18, a field such as
`phone: Phone = field(unique=True)` was one pickled column. Follow the steps in
[A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object),
which copy its values into the new columns. The generated revision drops the
pickled column, so an unedited revision loses the values. It also creates the
unique constraint, except on SQL Server. Create the constraint after the copy, and
on SQL Server add the `op.create_unique_constraint()` call shown below. The upgrade
fails when two rows hold the same value, so change the value in all but one first.
- **Existing SQL tables, `ValueObject()` field**: In 0.18, a field such as
`phone = ValueObject(Phone, unique=True)` already had one column for each field of
`Phone`. These steps use that field on a `Contact` aggregate. `Phone` has the
required fields `country_code` and `number`.

1. Find the rows where only one of `phone_country_code` and `phone_number` is
  empty. Fill the empty column, or clear both.
2. Find the rows that share the same `phone_country_code` and `phone_number`.
  Change or clear the value in all but one. On SQL Server, at most one row of
  the table can have both columns empty.
3. Write the revision. On SQLite, PostgreSQL, MySQL and MariaDB, run
  `protean db migrate -m "unique phone"`, and review the revision. It creates the
  constraint `contact_phone_country_code_phone_number_key`.

  On SQL Server, `protean db migrate`
  [misses unique constraints](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-migrate), and
  writes no revision when nothing else changed. Create an empty revision with
  `alembic -c migrations/alembic.ini revision -m "unique phone"`, and fill in
  both functions:

  ```
  # fragment
  def upgrade() -> None:
      op.create_unique_constraint(
          "contact_phone_country_code_phone_number_key",
          "contact",
          ["phone_country_code", "phone_number"],
      )


  def downgrade() -> None:
      op.drop_constraint(
          "contact_phone_country_code_phone_number_key", "contact", type_="unique"
      )
  ```
4. Run `protean db upgrade`.
- **Memory and Elasticsearch**: Neither has the constraint. The repository check
still runs before each save.

SQL Server counts two empty values as equal in a unique constraint. An optional
unique value object can be `None` in only one row there, the same as any optional
unique field.

---

## A field named `element_type` raises

`element_type` is a reserved field name. An aggregate, entity, value object,
command, event, query, projection or process manager that declares a field with
this name raises `IncorrectUsageError` when Python creates the class. So does a
class that lists its element base and a mixin that declares the field, as in
`class Book(LabelMixin, Aggregate)`. The message names the field and the class.
When an element decorator turns a plain `class Book(LabelMixin)` into the
element, Protean drops the mixin. That class has no such field and raises
nothing.

In 0.18, a class registered when its body declared the field in one of these
forms:

- A bare annotation, such as `element_type: str`. The element's kind, such as
`"AGGREGATE"`, became the default.
- A scalar field function, such as `String(default="retail")`. The element's
kind replaced the declared default.
- A plain default, such as `element_type: str = "retail"`. The field kept its
default.

A plain mixin listed before the element base registered with a bare annotation,
and the element's kind became the default. With a plain default or a field
function on that mixin, the class raised an error that did not name the field. A
mixin listed after the element base registered and added no field.

### Rename the field

1. Rename the field, such as to `category`.
2. On an aggregate, entity or projection that a database provider stores, keep
the stored name with `category = String(referenced_as="element_type")`.
3. On a value object that such an element holds in a field `label`, keep the
column with `category = String(referenced_as="label_element_type")`.
4. When you declared the field with a bare annotation or a field function,
correct each stored value that holds the element's kind.
5. Delete the cached entries of a cache-backed projection. A cache stores a
projection under its field names, and an entry with the old key raises
`ValidationError` when read.
6. On a process manager, or on a value object that one holds, let every active
instance complete before you deploy. A saved instance with the old key loads
with `category` set to `None`, also with `renamed_from`. A held value object
with the old key loads as a plain dict.
7. On a command or event, add
[`renamed_from="element_type"`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from) to the
renamed field. Stored messages that hold the old key then load.
8. On a value object that a command holds, process every stored command that
still waits for its handler before you deploy. A stored command or event
with the old key in its nested dict raises `DeserializationError` when read,
also with `renamed_from` on the value object's field.
9. On a value object that an event holds, bump the event's `__version__` and
register an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) that
renames the key inside the nested dict:

````

# fragment

class BookAdded(Event, part_of=Book): __version__ = 2 book_id = Identifier() label = ValueObject(Label)

class UpcastBookAddedV1ToV2( Upcaster, event_type=BookAdded, from_version=1, to_version=2, ): def upcast(self, data: dict) -> dict: label = data["label"] if label is not None: label["category"] = label.pop("element_type") return data

```

---

## A constructor refuses a dict where an object is expected

In 0.18, a constructor or an assignment built a value object or a child entity
from a plain dict. A dict in one of these fields now raises `ValidationError`.
The message names `from_dict`:

```

# fragment

Order(shipping_address={"city": "Pune"})

# ValidationError: {'shipping_address': ['Expected an Address object and got a dict. Build it with Address.from_dict(...).']}

```

The refusal covers these fields on every element that declares them:

- `ValueObject(Address)` and an annotation such as `Address | None`
- A list, a set or a dict of value objects
- `HasOne`, `HasMany` and an annotated child entity

These calls refuse a dict in the same way:

- `append()`, `extend()` and `+=` on a `HasMany` field of an aggregate or an entity
- `append()`, `extend()` and `+=` on a `List(content_type=ValueObject(Address))` field
  or a `list[Address]` field of an aggregate, an entity or a projection
- `add_<field>()` on an aggregate or an entity
- `replace()` on a value object

A list field of a value object, an event, a command or a query refuses every
in-place change with
[`IncorrectUsageError`](#list-dict-and-set-values-of-value-objects-and-messages-refuse-in-place-changes).

An in-place change to these fields runs no check, so a call such as `append()`
accepts a dict:

- A list or a dict of value objects on a process manager
- A `ValueObjectList` field, which is an
  [internal helper](https://docs.proteanhq.com/dev/api/fields/containers/#valueobjectlist), on an aggregate
  or an entity

`+=` on either list raises the error, but the list keeps the added dict.

A field that holds free-form JSON, such as `Dict()`, `dict[str, Any]` or an
untyped `List()`, still takes a dict.

### Who is affected

- Code that passes a request body to a constructor, as in `PlaceOrder(**payload)`,
  when the body holds a nested dict.
- A command handler that passes the plain dicts of a `List()` field to a
  `HasMany` field, as in `Order(items=command.items)`.
- An `@apply` method, an enricher or a test that writes a nested value as a dict.
- A `default_factory` that returns a dict for a value object field.
- A call to `dao.create()`, `dao.update()` or `query.update()` that passes a dict
  for a value object field.
- Code that calls `Metadata(**data)` with the metadata dict of a stored message.

### How to migrate

1. Build the object where the code writes a dict by hand:

```

# fragment

# Before

order = Order(shipping_address={"city": "Pune"})

# After

order = Order(shipping_address=Address(city="Pune"))

```
2. Call `from_dict` on the outer class where the code receives a nested dict:

```

# fragment

# Before

command = PlaceOrder(\*\*payload)

# After

command = PlaceOrder.from_dict(payload)

```

`from_dict` builds every nested dict. See
[`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) for the keys it
refuses.
3. Add `rebuild=True` when the dict comes from `to_dict()`, as
[Rebuild an object from `to_dict()`](#rebuild-an-object-from-to_dict) shows.

### Stored messages

Protean builds an event or a command from its stored message in
[rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode). A `from_dict`
that the class defines does not run on this load. A stored nested dict needs no
change. A stored message raises `DeserializationError` when it has no value for
one of these fields:

- A `timestamp()` field
- A required `auto()` field
- A field declared with `identifier=True`

When you added such a field after the messages were stored, write an
[upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) that adds the value.

A process manager loads when a stored value object dict no longer builds, for
example after the value object gained a required attribute. The field then holds
the plain dict, and the next handled event stores that dict again. Assign a new
value object to the field in a handler to replace the dict.

---

## `Custom` becomes `field(converter=..., serializer=...)`

`protean upgrade` rewrites a `Custom` field as an annotation with
[`field(converter=..., serializer=...)`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer):

```

# fragment

# Before

class Product(Aggregate): brand = Custom( Color, validators=[PlainValidator(parse_color)], serializers=[PlainSerializer(dump_color, return_type=str)], required=True, )

# After

class Product(Aggregate): brand: Color = field(converter=parse_color, serializer=dump_color)

```

**The stored value changes.** Protean 0.18 stored and published the result of
`Color.to_dict()`, and never stored what `dump_color` returns. The new field stores
and publishes what `dump_color` returns. When the two differ, make `parse_color`
accept both forms, because the rows and events written before the upgrade keep the
old one.

**A `Custom` field over a value object is embedded.** Protean 0.18 stored
`origin = Custom(Address)` in one column. On a SQL database, that column holds a
pickled dictionary. The field now has one column for each field of `Address`, such as
`origin_city`. Unpickle the stored values and write them to the new columns.

### Finish the rewrite by hand

The class of each of these rewritten fields raises `IncorrectUsageError` until you
change the field. A finding at the field names the change:

- a custom type with no `PlainValidator` or no `PlainSerializer`
- a lambda as the serializer, which has no return annotation
- a converter or a serializer on `int` or another type that needs neither, or on an
  Enum or a value object of the project

The command cannot tell that a class is an Enum or a value object when the class or
its base class comes from another package. The finding at the field then says so.
Remove `converter=` and `serializer=` from a field over such a type.

No finding reports a named serializer function that has no return annotation, or has
one that Protean cannot store. The same holds for a bound, such as `min_value`, that
does not fit the return type. No finding reports an Enum whose values are not all `str`
or all `int` when a call such as `float("inf")` or a project function gives the values,
or when a method of the Enum assigns `_value_`. The class raises in each case.

**The converter runs on fewer values.** Protean calls it only with a value that is
neither `None` nor an instance of the class. Protean 0.18 called the `PlainValidator`
function with an instance too, and with `None` when the field was required. Move a
check of an instance into `validators=[...]`.

The command leaves these calls unchanged, and exits `1`:

- a call with an `AfterValidator`, a `BeforeValidator`, a `WrapValidator` or a
  `WrapSerializer`
- a unique or indexed field over a custom type with a serializer, unless the source
  shows that the serializer returns a scalar type other than `str`
- `Custom(list)`, `Custom(set)` or `Custom(dict)`, which states no item type
- `Custom(list[str])` or another type that is not the name of a class
- `Custom` over an entity, an aggregate or a class that extends `TypedDict`
- `Custom` over a name from `typing` or `pydantic`, such as `HttpUrl`
- `Custom` over a plain `Enum` whose literal values are not all `str` or all `int`,
  such as `0.5`, or `"a"` beside `1`, or with a value that calls a class such as
  `datetime` or `Decimal`. An Enum declared as `class Rate(float, Enum)`
  stays too. The command rewrites both when a method of the Enum assigns `_value_`
- a `Custom` call outside a class field statement, such as in a function that returns
  the field

The [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/#custom-fields-left-unchanged)
gives the full rules for the calls that stay unchanged.

---

## Queries and indexes take domain names

Every query, sort and index names the attributes of the domain. A stored name
raises an error, on every adapter:

```

# fragment

shipments.query.filter(destination_city="Pune")

# KeyError: "`destination_city` on `Shipment` is a stored name, and a query

# takes the domain name: `destination__city`"

```

Change each name by this table:

| Attribute | In 0.18 | In 0.19 |
| --- | --- | --- |
| A value object's attribute | `destination_city` | `destination__city` |
| A field with `referenced_as="ref"` | The field name or `ref` | The field name |
| A `Reference` field `order`, when the identifier of `Order` is `id` | `order` or `order_id` | `order_id` |
| A `Reference` field `order`, when the identifier of `Order` is `order_code` | `order` or `order_order_code` | `order_order_code` |
| A `Reference` field `order` with `referenced_as="parent_ref"`, when the identifier of `Order` is `id` | `order` or `parent_ref` | `order_id` |
| The link of a child, when the identifier of `Order` is `order_code` and you change `items = HasMany(Item)` to `items: list[Item]` with no `via` | `order` or `order_order_code` | `order_id` |
| An attribute `city` of a value object, with `referenced_as="town"` | `town` | `destination__city` |

A plain field keeps its name. When two fields of a parent reach one child class
through separate links, a query names each link by its own name, such as
`lead_id` and `backup_id`. `raw()` queries still name the stored columns.

```

# fragment

# Before

shipments.query.filter(destination_city\_\_startswith="Pu").order_by("-destination_city") Index("carrier", "destination_city")

# After

shipments.query.filter(destination\_\_city\_\_startswith="Pu").order_by("-destination\_\_city") Index("carrier", "destination\_\_city")

```

### Who is affected

- **`filter()`, `exclude()`, `find_by()`, `order_by()`, `only()`, `F`,
  `count()`, `update_all()`, `delete_all()`, `delete_top()` and `claim()`**
  raise `KeyError` for a stored name, an unknown name, a whole value object, a
  `Reference` field or an association. The error comes from the call that takes
  the name. In 0.18, an unknown name inside a positional `Q` or an `F` raised
  when the query ran. In a positional `Q` on Elasticsearch, it matched nothing.
  `only()` on an association used to raise `NotSupportedError`.
- **`Index`** raises `IncorrectUsageError` at `Domain.init()` for the same
  names. The check now covers `where` as well as `fields`, `desc` and
  `include`.
- **A projection's `order_by` option** raises `IncorrectUsageError` at
  `Domain.init()` for the same names.
- **An `F` inside a collection**, as in `filter(retries__in=[F("cap")])`, raises
  `IncorrectUsageError`, at any depth of a list, tuple, set or dictionary. Pass the `F` as the whole value of a lookup such as
  `gt`.
- **An element with two attributes under one query name** raises
  `IncorrectUsageError` at `Domain.init()`. A field `ship__city` beside a value
  object `ship` with the attribute `city` is such a pair. Rename one of the
  fields.
- **A stored name that starts with `-`**, such as `referenced_as="-ref"`, raises
  `IncorrectUsageError`. A leading `-` in a sort key means descending order.
- **A `Record` from `only()`** holds each value under its domain name, on every
  adapter. In 0.18, a field with `referenced_as="ref"` came back as `ref`. Read
  it by the field name.
- **Elasticsearch users of `referenced_as`** get one correction. `delete_all()`
  on the field deletes the matching documents. In 0.18, it matched nothing.

### Database index names

An index on `destination__city` gets the default name the index on
`destination_city` had, such as `ix_shipment_destination_city`, so the database
needs no change. When another attribute has the default stored name
`destination_city`, the index name keeps both underscores, as in
`ix_shipment_destination__city`.

These declarations change the default name of the index:

| In 0.18 | In 0.19 | Default name in 0.18 | Default name in 0.19 |
| --- | --- | --- | --- |
| `Index("ref")`, for a field `reference` with `referenced_as="ref"` | `Index("reference")` | `ix_shipment_ref` | `ix_shipment_reference` |
| `Index("order")`, for a `Reference` field, when the identifier of `Order` is `id` | `Index("order_id")` | `ix_shipment_order` | `ix_shipment_order_id` |
| `Index("parent_ref")`, for a `Reference` field `order` with `referenced_as="parent_ref"`, when the identifier of `Order` is `id` | `Index("order_id")` | `ix_shipment_parent_ref` | `ix_shipment_order_id` |
| `Index("town")`, for the attribute `city` with `referenced_as="town"` | `Index("destination__city")` | `ix_shipment_town` | `ix_shipment_destination_city` |

To keep the existing index, pass its name, as in
`Index("reference", name="ix_shipment_ref")`.

`protean upgrade --check` reads the literal keys of `filter`, `exclude`, `Q`, `find_by`,
`order_by` and `only` calls. It reports a flattened name such as `destination_city` as
`STORED_NAME_QUERY_KEY`. It gives the same code to the `referenced_as` name of a field,
except on a `Reference`, `ValueObject`, `HasOne` or `HasMany` field. It reports the name of a `Reference`
field as `ASSOCIATION_NAME_QUERY_KEY`. Run it before you rewrite the source, because it
reads `referenced_as` names and `Reference` fields only from the old declarations. The
command does not report
[a name that another element declares](https://docs.proteanhq.com/dev/reference/cli/upgrade/#which-names-the-rules-read),
a name in another call such as `update_all()`, or a name in an `Index`. Search the
queries and indexes in the code for each of these names, then run the tests:

- each value object field name followed by one underscore, such as
  `destination_`;
- each `referenced_as` name;
- each `Reference` field name used as a query name, such as `filter(order=...)`.

---

## Identifier columns are NOT NULL, and indexes on optional fields gain a sort index

SQLite, MySQL, MariaDB and SQL Server sort NULL before every other value.
Protean places empty fields last in ascending order, so it puts a key before
each sort column that can hold NULL. A plain index does not hold that key, so
the database sorted the rows itself and read no index. Two schema changes let
an index serve these sorts.

The SQL adapter now declares each identifier column NOT NULL. A sort on the
identifier needs no key and reads the primary key. PostgreSQL, MySQL, MariaDB
and SQL Server already stored a primary key as NOT NULL, so only SQLite
tables change.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, each declared
`Index` that covers an optional field gains a second index. Its name is the
declared index's name with an `_nl` suffix, such as `ix_order_placed_at_nl`.
Protean shortens a name that is longer than the database allows and ends it
with a hash of the full name. MySQL and MariaDB allow 64 characters. The second
index puts each optional column's key before the column. SQLite and MySQL hold
the key in the index. MariaDB and SQL Server hold it in a generated column
named `_nl_<column>`. Protean maps no field to the generated column, so entities
and `to_dict()` leave it out. A raw `SELECT *` on the table returns it. The
declared index stays, and filters keep reading it. PostgreSQL gets no second
index. Protean leaves out a sort index that would pass the database's key
limits: 3072 bytes or 16 key parts on MySQL and MariaDB, and 1700 bytes or 32
key columns on SQL Server. A sort on that index's fields then sorts the
matching rows. Protean builds no second index on MySQL before 8.0.13. The
server sorts the matching rows itself. `protean schema render --indexes`
renders the declared indexes only, with no sort index and no generated column.

The outbox table follows the same rule. Its `ix_outbox_active`,
`correlation_id` and `ix_outbox_hold_back` indexes cover optional fields, so
the outbox gains three sort indexes, and on MariaDB and SQL Server the
generated columns they read. Each outbox insert and status update writes them.

```

[databases.default] provider = "sqlite" database_uri = "sqlite:///app.db" null_sort_indexes = false

```

Set `null_sort_indexes = false` on a database to build only the declared
indexes and no generated columns. Sorts return the same order either way. On a
database that already has sort indexes, the next generated migration drops
them, and on MariaDB and SQL Server it drops the generated columns too. On
SQLite, a table that declares an `Index.from_sql` without a `name` keeps its
sort indexes, and you drop them by hand.

### Who is affected

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get the
  NOT NULL identifier and the sort indexes.
- **Existing deployments**: Protean does not change an existing table. Generate
  a migration, review it, and apply it:

```

protean db migrate -m "add sort indexes" protean db upgrade

```

Schema autogenerate adds each sort index in the model, and the generated
column on MariaDB and SQL Server. The model has no sort index on a MySQL server
before 8.0.13. On SQLite, schema autogenerate leaves the nullable identifier
column of an existing table as it is, because changing it copies the whole
table. Protean writes no NULL identifier, so only raw SQL can store one in that
column. A table created on 0.19 refuses a NULL identifier.

A migration carries the sort-index DDL of the MySQL server that generated it.
The migration fails on MySQL before 8.0.13 when it contains a functional index.
Schema autogenerate proposes adding sort indexes after an upgrade from MySQL
before 8.0.13 to 8.0.13 or later. It proposes removing existing sort indexes
when the server reports a version before 8.0.13. Set
`null_sort_indexes = false` to keep one schema when environments run MySQL on
both sides of 8.0.13.

---

## Two events or commands with one class name raise at `domain.init()`

An event or command's type string is `Domain.ClassName.vN`. It holds no module
and no aggregate. Before 0.19, a domain could register two events or commands
with one class name, such as a `Cancelled` event in an `orders` module and
another in a `shipments` module. At one version, both classes got one type
string, and a stored message of either class loaded as the class registered
last. At different versions, their upcasters joined one chain.

`domain.init()` now raises `ConfigurationError` when two events or commands
share a class name, at any versions. An event and a command with one name raise
too. `protean check` reports the same error. The message names each class by
its module and class name:

```

# fragment

class Cancelled(Event, part_of=Order): # in orders/events.py order_id = Identifier(required=True)

class Cancelled(Event, part_of=Shipment): # in shipments/events.py shipment_id = Identifier(required=True)

# ConfigurationError: {'element': 'Events and commands in domain `Shop` must

# have unique class names: `Cancelled` (event orders.events.Cancelled, event

# shipments.events.Cancelled). Rename one class, or keep the newest version and

# add an upcaster from each older one.'}

```

The check also counts the fact event of each aggregate with `fact_events=True`
and the transition event of each process manager. Two aggregates named `Order`
with fact events collide on `OrderFactEvent`, and the message names the two
aggregates. Python can import one file under two module paths, such as
`shop.orders.events` and `orders.events`, which gives two classes with one name.
The message names that case, and the fix is to import the module under one
path.

Rename one class, such as `OrderCancelled`. A stored message keeps the type
string it was written with, so the stored messages of both classes still carry
`Shop.Cancelled.v1`. After the rename, the domain reads each `Shop.Cancelled.v1`
message as the class that kept the name `Cancelled`. A message of the renamed
class then fails validation with a `DeserializationError`, or loads as the other
class when the fields fit. When you rename both classes, reading a
`Shop.Cancelled.v1` message raises `DeserializationError`:

```

Failed to deserialize message <message id>: Message type Shop.Cancelled.v1 is not registered with the domain.

```

Before you deploy the rename, rewrite the type of each stored message of the
renamed class. A stored message records the class that wrote it in
`metadata.domain.fqn`, such as `orders.events.Cancelled`. It also sits in a
stream of its aggregate, such as `shop::order-<id>`. Select the messages whose
`metadata.headers.type` is `Shop.Cancelled.v1` and whose `metadata.domain.fqn`
names the renamed class. Set their type to `Shop.OrderCancelled.v1`, in
`metadata.headers.type` and in the event store's own type column where it has
one.

When the two classes are two versions of one event, keep the class at the newest
version and delete the older class. Register an upcaster from each older
version, so every stored version loads as the newest class:

```

# fragment

class OrderPlaced(Event, part_of=Order): __version__ = 2 order_id = Identifier(required=True) currency = String(default="USD")

class UpcastOrderPlacedV1ToV2( Upcaster, event_type=OrderPlaced, from_version=1, to_version=2, ): def upcast(self, data: dict) -> dict: data["currency"] = "USD" return data

```

`domain.init()` also raises `ConfigurationError` for an upcaster whose
`event_type` is a class that the domain does not register but that shares its
name with a registered event or command. Before 0.19, the upcaster joined the
chain of the registered class. Pass the registered class as `event_type`.

An upcaster raises `IncorrectUsageError` for a `from_version` or
`to_version` of `True` or `False`. Before 0.19, it read `True` as version 1.
Write the version as an integer.

---

## A `uuid` identity is a `UUID` object

Before 0.19, a domain with `identity_type = "uuid"` gave the added `id` the
text of a UUID. An `auto()` field annotated `uuid.UUID` already held a
`uuid.UUID` object.

The added `id` now holds a `uuid.UUID` object. An `auto()` field annotated
`str`, an `Auto` field and an `Identifier` field still hold the text.
`to_dict()` and event and command payloads still write the text, so the data
Protean writes does not change.

```

# fragment

customer = Customer(name="Jane Doe")

customer.id # UUID('9cf4ddc4-2919-4021-bd1a-c8083b5fdda7') customer.to_dict()["id"] # '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7'

```

For a field that holds the object, the constructor and a repository's
`get()` accept the object or its text. Text that is not a UUID raises
`ValidationError`, which names the identifier field.

`_create_new()` now converts the identity as the constructor does. An
identifier annotated `uuid.UUID` gets a `UUID`, where it got text before.

The added `id` takes its form from the active domain's `identity_type`. On
an `integer` domain, a `UUID` passed as `id` now stays a `UUID`. Before 0.19
it became text.

### Who is affected

- **Code that compares a `uuid` identity with text**: A `UUID` never equals
  its text, so `customer.id == "9cf4ddc4-..."` is now `False`. Compare with
  `str(customer.id)` or with a `UUID`.
- **Code that uses the identity as a dict key or in a set beside text**:
  Convert the text with `uuid.UUID(...)`, or the identity with `str(...)`.
- **Code that passes the identity where text is required**, such as string
  concatenation or a library that checks for `str`: Pass `str(customer.id)`.
- **Code that passes the identity to a field annotated `str` or declared
  `String()`** on an event, a command or an aggregate: That field raises
  `ValidationError` ("Input should be a valid string"). Annotate the field
  `uuid.UUID` or declare it `Identifier()`, or pass `str(customer.id)`.
- **Code that catches `ObjectNotFoundError` from `get()`**, for example to
  return HTTP 404: `get("not-a-uuid")` and `get(5)` now raise
  `ValidationError`, and `get_or_none("not-a-uuid")` raises it too. Catch
  `ValidationError` as well, or check the text with `uuid.UUID(...)` first.
- **Stored identities that are not lower-case UUID text**: Upper-case UUID
  text, or UUID text without hyphens, from an `id` you passed. `get()` turns
  the text into a `UUID`, and Elasticsearch and the event store then look up
  the lower-case text, so they miss such a document or stream. A stored `id`
  that is not a UUID, such as `"ORD-1"`, makes `get("ORD-1")` raise
  `ValidationError`, and loading its row raises it too. SQLite and PostgreSQL
  store the identity in a UUID column and are unaffected. Before you
  upgrade, rewrite each such identity as lower-case UUID text, or set
  `identity_type = "string"`.
- **Code that builds or loads objects outside a domain context**: The added
  `id` keeps the type of the value it is given there, so text stays text. Build and load
  objects inside `domain.domain_context()`.

---

## A child with a `Reference` to another class gains a parent link

Before 0.19, a child entity that declared a `Reference` to any class got no
`Reference` to its parent. In 0.19, Protean adds the parent `Reference` unless
the child declares a `Reference` to the parent, or a field under the parent's
name, such as `order`. In this example,
`OrderItem` now has an `order` field and stores the link `order_id`:

```

# fragment

class OrderItem(Entity, part_of=Order): warehouse = Reference(Warehouse)

```

Add the link column, such as `order_id`, to the child's table before you
deploy. On a SQL database, `protean db migrate -m "..."` writes the migration.

---

## `Float` and `Integer` fields reject a boolean

A `Float` or `Integer` field accepted `True` and `False` and stored them as
`1.0` and `0.0`, or `1` and `0`. A `List` of `Float` or `Integer` did the same
for each element. A flag passed to a numeric field by mistake was saved as a
number with no error.

The fields now reject `True` and `False` with a `ValidationError` keyed on the
field name. This holds at construction on aggregates, entities, value objects,
commands and events, and on assignment to an aggregate or entity field. The fields accept every other value
they accepted before, including a string that holds a number. `Decimal` and
`Boolean` fields are unchanged.

```

# fragment

reading = Reading(count=True)

# ValidationError: {'count': ['Input should be a valid number, not a boolean']}

```

When your code means to store a flag as a number, convert it first:

```

# fragment

reading = Reading(count=int(is_enabled), temperature=float(is_enabled))

```

An event stored before 0.19 with `true` or `false` in a `Float` or `Integer`
field now raises `DeserializationError` when it is read back. Correct the
stored data, or raise the event's version and register an upcaster from the
old version to the new one that converts the value to a number. When you
correct a stored payload in place, also set `metadata.envelope.checksum` to
`MessageEnvelope.compute_checksum(corrected_payload)`, imported from
`protean.utils.eventing`. Protean checks the checksum when it reads the event,
and a payload that no longer matches raises `DeserializationError`. See
[Bump the version and write upcasters](https://docs.proteanhq.com/dev/guides/evolving-events/#bump-the-version-and-write-upcasters).

---

## `DateTime` fields hold UTC-aware values

A `DateTime` field kept the value it was given. A naive value stayed naive, and
an aware value kept its offset. SQLite, MySQL, MariaDB and SQL Server returned a
UTC-aware value on load. PostgreSQL returned a naive value, and the memory
provider returned what was saved. A value read after a load could then differ
from the same value before the save. A field that declared naive `choices`
rejected the aware value that SQLite, MySQL, MariaDB or SQL Server returned on
load.

A `DateTime` field now holds every value as a UTC-aware `datetime`. The field
reads a naive value as UTC and converts an aware value to UTC. A naive string,
such as `"2026-01-01T09:00:00"` in a stored event payload, is read as UTC too.
`Date` fields are unchanged. Among the fields that an element class declares, or
takes from a plain mixin's `field()`, the rule covers these, with or without
`| None` on the field:

- a field annotated `datetime`
- each element of a `List(content_type=DateTime())` or `list[datetime]` field
- each item of a `set[datetime]` field
- each value of a `dict[str, datetime]` field
- each item of a `list[datetime | None]` or `set[datetime | None]` field, and
  each value of a `dict[str, datetime | None]` field, where `None` stays `None`
- each `datetime` in a `List()` field whose `content_type` is one of the list,
  set or dict types above, such as `List(content_type=set[datetime])`

The rule skips a field that the element takes from a Pydantic model that is not a
Protean element, and a field that a plain mixin annotates without `field()`. To
apply the rule, declare the field on the element class.

A plain value over a field inherited from another Protean element, such as
`at = datetime(2026, 1, 1)` on a plain mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

A `Status` field whose Enum has `datetime` values keeps each value as the Enum
declares it. So does a `List()` field whose `content_type` is a `Literal` of
`datetime` values with `| None`.

The rule also covers the fact event class of an aggregate with
`fact_events=True` and a value object class from `value_object_from_entity()`.
It covers the value objects that either class holds for `HasOne` and `HasMany`
fields too. The copy of a declared field follows the rule of that field, so the
copy of a field that skips the rule skips it too. One copy differs. When a
Pydantic model types a field with a
[shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types), such as
`type Moment = datetime`, the field skips the rule and its copy follows it.

When a `List()` field holds `Status` items over an Enum with naive `datetime`
values, its copy now refuses those values, as the field does.

The copy of a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field
follows the rule of a field declared with the method's return type. The copy of a
`ValueObject` field applies this to the `@computed` methods of its value object.
The aggregate, entity or value object keeps each `datetime` that the method
returns as given. To read the same value from both, return a UTC-aware
`datetime`.

The save of an aggregate with `fact_events=True` now raises `ValidationError`
when a `@computed` method returns a `datetime` outside the supported range in
UTC. The save also raises it when a returned set has fewer items than the
`min_length` of its type, after equal instants count as one.

A fact event stored before the upgrade can hold a naive `datetime`. A projector
now reads that value as UTC when the copy follows the rule. In a projector that
compares it with a naive value, compare with an aware value instead. The value
of a copy that skips the rule stays naive.

```

# fragment

meeting = Meeting(at=datetime(2026, 1, 1, 9)) meeting.at

# datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)

meeting = Meeting(slots=[datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2)))]) meeting.slots

# [datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)]

```

`update_all()` and `claim()` convert each `datetime` in the list, set and dict
fields above to UTC before they store it. A filter on one of these fields
converts each `datetime` in its value the same way, and so does
`filter_<children>()` on a parent. Each of them also parses text inside the
collection, such as `["2026-01-01T09:00:00"]`, as the field does. On a scalar
`DateTime` field, `filter_<children>()` compares with `==`, so pass it an aware
value.

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON
text. A row saved before the upgrade can hold a `datetime` there with no offset,
or with an offset other than UTC. The row loads in UTC, but an `exact` or `in`
filter on the list, set or dict field does not find it.

The check of a `unique=True` field compares the same text, so it does not find
the row either. A new row with the same instants then saves as a duplicate.
Rewrite the rows of a unique field before the upgraded application writes to the
table.

A stored `datetime` that falls outside the supported range in UTC, such as
`9999-12-31T23:59:59-05:00`, fails to load. Correct its text in the database
before you rewrite the rows.

A stored fact event fails to load when a field that follows the rule holds such a
value. It also fails to load when a set field has fewer items than its
`min_length`, after equal instants count as one. Correct the stored payload and
its checksum, as [the entry on boolean values](#float-and-integer-fields-reject-a-boolean)
describes.

To rewrite the text of a `slots` list:

1. If the field is unique, list the rows that hold the same instants. The
   database refuses the second row of such a group when the script in step 2
   saves it. Change or delete the extra rows first.

```

# fragment

from collections import defaultdict

with domain.domain_context(): ids = defaultdict(list) for meeting in domain.repository_for(Meeting).query.limit(None): if meeting.slots is not None: ids[tuple(meeting.slots)].append(meeting.id) print([group for group in ids.values() if len(group) > 1])

```

For a set field, use `frozenset(meeting.slots)` as the key. For a dict
field, use `frozenset(meeting.slots.items())`.
2. Assign the field a copy of its value and save each row. The script skips a
row that holds the JSON value `null`, which loads as `None`.

```

# fragment

with domain.domain_context(): repository = domain.repository_for(Meeting) for meeting in repository.query.filter(slots\_\_isnull=False).limit(None): if meeting.slots is None: continue meeting.slots = list(meeting.slots) repository.add(meeting)

```

For a set field, use `set(meeting.slots)`. For a dict field, use
`dict(meeting.slots)`. A value object is immutable, so for a collection
inside one, build a new value object from its values and assign it to the
aggregate's field.

Python raises `TypeError` when it compares a naive `datetime` with an aware one
using `<` or `>`. Code that compares a field with a naive value, such as
`datetime.now()`, now raises:

```

# fragment

if meeting.at < datetime.now(): ...

# TypeError: can't compare offset-naive and offset-aware datetimes

```

Compare with an aware value instead:

```

# fragment

from datetime import UTC, datetime

if meeting.at < datetime.now(UTC): ...

```

An `==` comparison between a naive and an aware value raises no error and
returns `False`. Check each `==` against a `DateTime` field too.

A field declared with `default=datetime.now` gets the host's local time, and
the field reads it as UTC. Declare `default=lambda: datetime.now(UTC)` instead.

`DateTime(...)` converts its `choices` to UTC when it is declared. A naive
choice is read as UTC, so `DateTime(choices=[datetime(2026, 1, 1, 9)])` accepts
09:00 UTC, the same instant at another offset, and the naive value. The
`FieldSpec` that `DateTime(...)` returns holds each choice UTC-aware in its
`choices`. A list, tuple or set keeps its type there, and any other iterable,
such as a dict, becomes a tuple. An `Enum` class of choices keeps its values
unchanged, and the field reads each naive value as UTC when it builds its type.
Both forms list each choice as UTC-aware in the JSON schema
(`"2026-01-01T09:00:00Z"`) and in the IR (`"2026-01-01T09:00:00+00:00"`). A
committed `.protean/ir.json` goes stale when it lists a datetime choice that is
naive or not in UTC, so regenerate it. A field with datetime `choices` now also
accepts a string, such as `"2026-01-01T09:00:00+00:00"`, that parses to one of
the choices. A timestamp, such as `0`, still fails the choice check.

PostgreSQL now stores a `DateTime` value in UTC, whatever the session time
zone, and returns it UTC-aware on load. The column definition is unchanged.
PostgreSQL used to store an aware value in the session's time zone, and a
naive value unchanged. A row written from an aware value in a session outside
UTC holds that zone's local time, and is now read as UTC. Stop every writer,
then convert those rows once. When every row in a column was written from an
aware value in one zone, this statement converts `placed_at` on an `orders`
table from `Asia/Kolkata` to UTC:

```

UPDATE orders SET placed_at = (placed_at AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'UTC';

```

The column does not record whether a row came from a naive or an aware value,
or from which session zone. When a column mixes them, identify the affected
rows from the application's history first, and convert only those rows, each
from its own zone.

---

## `time` fields refuse a UTC offset

A `datetime.time` field accepted a `time` with a `tzinfo`. In Protean 0.18, each
database treated the value differently:

- **PostgreSQL**: The adapter stored the offset as text in a `VARCHAR` column.
- **SQL Server**: The save dropped the offset with no error.
- **SQLite and Elasticsearch**: Every save of a `time` failed, with or without an
  offset.

A `time` field that an element class declares, or takes from a plain mixin's
`field()`, now holds only a time with no `tzinfo` or UTC offset:

```

# fragment

class Shop(Aggregate): opens: time

Shop(opens=time(9, tzinfo=UTC))

# ValidationError: {'opens': \['A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive `time`, and keep the time zone in a field of its own'\]}

```

The rule covers `time`, `list[time]`, `set[time]` and `dict[str, time]`, with or
without `| None`, on every kind of element. A plain value over a
field inherited from another Protean element, such as `opens = time(1)` on a plain
mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

The rule skips a field that the element takes from a Pydantic model that is not a
Protean element, and a field that a plain mixin annotates without `field()`. A
query on such a field accepts the values that the field holds. To apply the rule,
declare the field on the element class.

These uses now raise too:

- Text with an offset, such as `"09:00:00Z"`, raises `ValidationError` when the
  field or an `update_all()` takes it.
- A number, such as `3600`, raises `ValidationError` when the field or an
  `update_all()` takes it. The field read it as seconds after midnight UTC.
- A `time` with a `tzinfo` in a repository query's filter or in an
  `update_all()` raises `ValidationError`.
- When an element class or a plain mixin's `field()` declares a `time` field by
  its annotation, a default or choice with a `tzinfo` raises
  `IncorrectUsageError`. The error comes as Python creates the class, or at
  `domain.init()` when the annotation holds a name that Python cannot resolve
  while it creates the class. On a field with a `before`, `wrap` or `plain` Pydantic
  validator, Protean skips this check of the default and validates the default
  when you build an instance with it.

### Keep the time zone in its own field

```

# fragment

class Shop(Aggregate): opens: time time_zone: str = field(max_length=64)

Shop(opens=time(9), time_zone="Europe/Paris")

```

Replace a number of seconds with a `time`, such as `time(1)` for `3600`.

### Convert a PostgreSQL column that holds `time` text

Protean 0.18 created a `VARCHAR` column for a `time` field on PostgreSQL. Protean
now creates a `TIME` column.

Until you convert the old column:

- **Filters**: A filter on the field fails with `operator does not exist`.
- **A field that refuses an offset**: A row with an offset fails to load.
- **A field that skips the rule**: A row with an offset such as
  `09:30:00+05:30` loads and keeps the offset. A row with an offset that has no
  minutes, such as `09:30:00+00`, fails to load.

To convert the column:

1. When the offsets matter to your application, copy each one to the field that
   holds the time zone. The next step removes them.
2. Convert the column with the
   [PostgreSQL statement for a `time` column](#convert-time-and-timedelta-columns-on-postgresql).

The column of a value object's `time` field, such as `window_opens`, needs the
same statement. For the `VARCHAR[]` column of a `list[time]` field, see
[Convert the column](#convert-a-list-or-set-column-on-postgresql).

### Remove the offset from event text

Protean 0.18 could not store a `time` in an event or a command, so an event could
carry one only as text, in a `str` field. When an `@apply` method assigns that
text to a `time` field that the aggregate class declares, text with an offset now
raises `ValidationError` and the aggregate fails to load. Write an
[upcaster](https://docs.proteanhq.com/dev/guides/evolving-events/index.md) for the event that removes the offset.

---

## A `str` or collection field refuses an empty value

Before 0.19, a field declared by its annotation accepted an empty value.
`body: str` and `nickname: str = "anon"` accepted `""`, `slots: list[str]`
accepted `[]` and `[""]`, and `nick: str = ""` built.

Protean now applies these rules to a field declared by its annotation:

- A `str` field with no `| None` refuses `""`, with or without a default.
- Each item of a `list[str]` or `set[str]` refuses `""`. The message names the
  item by its index in a list, as in `item 1: ...`, and by its value in a set,
  as in `item '': ...`.
- A `list`, `set` or `dict` field with no default refuses `[]`, `set()` or `{}`.
- A `str` field with no `| None` and the default `""` raises
  `IncorrectUsageError` when Python creates the class.
- A `str` field with no `| None` and no `min_length` that declares
  `max_length=0` or the choice `""` raises `IncorrectUsageError` when Python
  creates the class. A `list`, `set` or `dict` field with no default and no
  `min_length` that declares `max_length=0` raises the same error.
- The IR records each of these fields with `"min_length": 1`, except a `set`
  field. The IR records a `set` field with the `String` type, where a
  `min_length` would read as a count of characters, so its entry carries no
  `min_length`.
- A fact event or a value object that `value_object_from_entity` builds keeps
  the `min_length` of each field it copies.
- An annotation on a plain mixin follows the same rules when it has no value, a
  plain default or a `field()`. A plain mixin is a base class that is neither a
  Protean element nor a Pydantic model.
  [Defining fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md) lists the mixin fields the
  rules skip.

A `str | None` field accepts `""`, and so does an item of a
`list[str | None]`. A field function such as `String()` or `List()` keeps its
rules on which values it accepts.

An error that Pydantic reports on a list or set item now starts with the
item's name. A field validator's error, such as the boolean check on a
`list[int]`, sits on the whole field and names no item. A field declared with
`List()` names the item too:

```

# fragment

class Calendar(Aggregate): slots = List(content_type=String)

Calendar(slots=["09:00", 1])

# ValidationError: {'slots': ['item 1: Input should be a valid string']}

```

```

# fragment

class Note(Aggregate): body: str slots: list[str]

Note(body="", slots=[])

# ValidationError: {'body': ['String should have at least 1 character'],

# 'slots': ['List should have at least 1 item after validation, not 0']}

Note(body="Call back", slots=["09:00", ""])

# ValidationError: {'slots': ['item 1: String should have at least 1 character']}

class Member(Aggregate): nick: str = ""

# IncorrectUsageError: Field `nick` has the default `""`, and a `str` with no

# `| None` refuses `""`. To allow an empty value, add `min_length=0` to the

# field, as in `nick: str = field(default="", min_length=0)`.

```

### Who is affected

Code that builds an element with `""` in a `str` field, or with an empty
`list`, `set` or `dict` in a collection field that has no default, now gets a
`ValidationError`. A class that declares a `str` field with no `| None` and no
`min_length`, and gives it the default `""`, fails when Python creates it.

Stored data that holds an empty value no longer loads, and this includes a field
that a plain mixin annotates. A repository that reads a row with `""` in such a
`str` field, with `[]` in such a collection field, or with `[""]` in a
`list[str]` field, raises `ValidationError`. A stored event with such a value raises
`DeserializationError` when `to_domain_object()` builds it. So a projection
rebuild or an event-sourced aggregate that replays old events fails on that
event.

Code that compares the text of a list or set item error gets the new
`item <name>:` start of the message.

An assignment to a process manager field that fails validation raises
Protean's `ValidationError`, as an assignment on an aggregate, entity or
projection does. Before 0.19, it raised `pydantic.ValidationError`. The change
covers every field of a process manager, including a field this release does
not change. Catch `protean.exceptions.ValidationError` and read its `messages`
in place of `pydantic.ValidationError` and its `errors()`.

### How to migrate

Declare each field whose empty value is valid with `field(min_length=0)`, or
give a collection field a default factory:

```

# fragment

caption: str = field(min_length=0) # accepts "" nick: str = field(default="", min_length=0) # was nick: str = "" slots: list[str] = field(min_length=0) # accepts [] tags: list[str] = field(default_factory=list) # accepts [], defaults to []

```

For a field that a plain mixin annotates, add the declaration to the mixin or to
the element class.

`field(min_length=0)` on `slots` sets the list's minimum length to 0, and each
item still refuses `""`. Declare `slots: list[str | None]` when an item may be
empty.

`items: list[Money] = field(default_factory=list)` declares a list of value
objects that accepts `[]`.

For stored data, declare `field(min_length=0)` on each field whose stored
values hold an empty value. Or write an
[upcaster](https://docs.proteanhq.com/dev/guides/evolving-events/index.md) for each stored event, or a data
migration for each table, that replaces the empty value.

---

## Event handler and projector categories get the domain prefix

**Behaviour change, event handlers that set `stream_category` or
`source_stream`, and projectors that set `stream_categories`.** Protean now
prefixes each of these values with the domain name when the value has no `::`.
In a domain named `ecommerce`, `stream_category="all_orders"` registers as
`ecommerce::all_orders`, which is the category an aggregate with
`stream_category="all_orders"` writes to. Two values stay as written: `$all`,
and a value that already contains `::`, such as `billing::invoice`.

An aggregate's category follows a different rule. Protean prefixes it even
when it contains `::`, so an aggregate with `stream_category="billing::invoice"`
in a domain named `ecommerce` writes to `ecommerce::billing::invoice`. To read
that aggregate, a handler names `ecommerce::billing::invoice` or uses
`part_of`.

The handler and the projector now read the same streams on the memory store
and on Message DB. Before, Message DB delivered nothing to a bare category, and
the memory store delivered the events because its category match was looser.
A bare `source_stream` never matched before, because the origin stream in an
event's metadata always carries the domain prefix.

The category also names the handler's position stream
(`position-<Handler>-<category>`) and its dead-letter stream
(`<category>:dlq`). A handler with a bare category finds no stored position under
the prefixed name, so at its first start after the upgrade it reads the
category from the first event. On Message DB, the handler never received these
events before, so it now handles every event the category already holds. Check
that its side effects are safe to run for past events before you deploy. The
positions and dead-letter messages stored under the bare name stay where they
are.

A handler that read streams written without a domain prefix, for example by a
producer outside Protean, can no longer name them with a bare value. Subscribe
it to `$all` and filter the events in the handler, or consume the stream with
a [subscriber](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md).

Code that compares `meta_.stream_category` to a bare string compares it to the
prefixed value:

```

# fragment

assert OrderReportHandler.meta\_.stream_category == "ecommerce::all_orders"

```

---

## Elasticsearch prefixes a database model's `schema_name`

**Breaking, every Elasticsearch database that sets `NAMESPACE_PREFIX` and has a
database model with its own `schema_name`.** Before 0.19, the Elasticsearch
provider used the `schema_name` of a database model that does not subclass
`ElasticsearchModel` as the index name with no prefix. The provider now adds
the prefix to that name, as it does to a derived name. Under the prefix `prod`, a model with `schema_name="customer_index"`
reads and writes the index `prod_customer_index`, where it used
`customer_index` before.

An `ElasticsearchModel` that declares an inner `Index` class with a `name`
keeps that name as given, with no prefix.

### How to upgrade

Pick one of these for each such model:

1. Reindex the existing data from `customer_index` into `prod_customer_index`
   with the Elasticsearch reindex API before you deploy.
2. Keep the old index. Declare an inner `Index` class on an `ElasticsearchModel`
   with `name = "customer_index"` in place of `schema_name`.

---

## A Unit of Work refuses the work of another domain

A Unit of Work started under one domain's context joined an open Unit of Work of
another domain. Both domains' repositories then shared one database session per
provider name, and a row could land in the other domain's database.

`TransactionError` is now raised in these cases:

- A Unit of Work starts under one domain's context inside an open Unit of Work
  of another domain.
- A repository of one domain reads or writes inside an open Unit of Work of
  another domain. Event-sourced and projection repositories raise too.
- `add()` runs with no Unit of Work open, on a repository of a domain other than
  the active one. `add()` starts its Unit of Work in the active domain.
- An aggregate that is not event-sourced reads the stored children of a `HasOne`
  or `HasMany` field inside an open Unit of Work of another domain. The aggregate
  reads them when it is built or loaded, also when a DAO from `outside_uow()`
  loads it. A `HasMany` field reads nothing when the constructor receives its
  children. A `HasOne` field reads nothing when the constructor receives its child
  or `None`.
- `rebuild_projection()` or `rebuild_all_projections()` of one domain runs inside
  an open Unit of Work of another domain.
- A synchronous event handler of one domain sends a synchronous command under
  another domain's context. In 0.18 the command's rows went to the right
  database when the event handler had used no repository of its own domain. The
  event handler runs after the commit, so the first domain's rows are already
  stored when the error is raised.

```

# fragment

with sales.domain_context(): with UnitOfWork(): sales.repository_for(Order).add(order) with billing.domain_context(): with UnitOfWork(): billing.repository_for(Invoice).add(invoice)

# TransactionError: Domain 'Billing' cannot work inside a UnitOfWork started in

# domain 'Sales'. Run each domain's work in its own domain context, outside the

# other domain's UnitOfWork.

```

End the first domain's Unit of Work before the second domain's work starts:

```

# fragment

with sales.domain_context(): with UnitOfWork(): sales.repository_for(Order).add(order)

with billing.domain_context(): with UnitOfWork(): billing.repository_for(Invoice).add(invoice)

```

The two Units of Work are separate transactions. When the second one fails, the
first one stays committed.

The Unit of Work of a command handler or an event handler starts in the active
domain. Move the other domain's work out of the handler. Nested Units of Work of
one domain still join the outermost one.

A synchronous command is stored in its domain's event store before its handler's
Unit of Work starts. When that Unit of Work raises `TransactionError`, the stored
command stays there, and no handler runs it later. Send the command again outside
the other domain's Unit of Work.

Rows and events written before the upgrade stay where they are. If your code ran
one of these cases, look in each domain's database for rows of the other domain.
Events of an event-sourced aggregate could go to the other domain's event store,
so look there too.

---

## A load checks every stored value

A database load and a projection cache read build each element in the
[rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) of `from_dict`.
The build generates no identity and fills no time field from the clock. It
raises `ValidationError` for an identifier, a `timestamp()` field or a required
`auto()` field that has no stored value. This load reads a row whose `placed_at`
column is empty:

```

# fragment

domain.repository_for(Order).get(order_id)

# ValidationError: {'placed_at': ['Input should be a valid datetime']}

```

As in 0.18, a stored value that breaks a field check or a `post` invariant also
raises `ValidationError` on a load. The 36-character limit on a UUID identifier
does not apply to a load.

The build turns each nested dict into its value object before the `before`
validators of the outer field run. A `before` validator on a
`list[LineTag]` field that renames a key of a stored dict therefore no longer
sees the dict.

The event store builds an aggregate from its snapshot in the same way. It
discards a snapshot that breaks a check or holds no value for a `timestamp()`
field, and replays the aggregate from its events.

### Correct the stored data

1. Load every row of each aggregate and projection on a copy of the production
   database, and collect each `ValidationError`.
2. Write a data migration that corrects the rows, or loosen the rule that
   refuses them.
3. Fill the column of each `timestamp()` or `auto()` field you added since the
   rows were stored.
4. If a `before` validator rewrites the stored dicts of a value object field,
   rewrite those dicts in a data migration. Then remove the validator.
5. Delete the cached entries of a projection that gained a `timestamp()` or
   `auto()` field, and rebuild the projection. An entry cached before the field
   existed raises on each read.

### Rebuild an object from `to_dict()`

`type(obj)(**obj.to_dict())` raises `TypeError` when the class has an
`init=False` field. Pass the dict to `from_dict` with `rebuild=True`:

```

# fragment

# Before

copy = Order(\*\*order.to_dict())

# After

copy = Order.from_dict(order.to_dict(), rebuild=True)

```

See [rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) for the keys
it takes.

---

## An event-sourced rebuild checks the state after the last event

In 0.18, every field of an event-sourced aggregate started a rebuild with `None`.
Now each field starts with one of these values:

- **Identifier:** `None`, even when it has a constant default.
- **Field with a constant default:** That default. A `ValueObjectList` field starts
  with `None`, as in the constructor.
- **Field with `default_factory=list`, `set` or `dict`:** An empty collection.
- **Any other field:** `None`. Protean does not call its factory.

After the last event, Protean runs every field check and every `post` invariant
once, on the aggregate and its child entities. A field that refuses `None` and
still holds `None` raises `ValidationError`:

```

{'placed_on': \['holds `None` after the last event, and the field does not accept `None`. The creation event must carry it, and its `@apply` method must set it'\]}

```

`raise_()` refuses the same field at the first event of a new aggregate, with
"after the first event" in the message. It then runs every field check and every `post`
invariant on the state that the event gives a blank aggregate. When a check fails,
Protean saves no event. Protean sets a `timestamp()` field from the event's time, so no
event needs to carry it.

### Who is affected

- **Unset required field:** The creation event or its `@apply` method leaves out a
  field that refuses `None`, or leaves out the identifier, even one with a constant
  default.
- **Field filled by a factory:** A field that refuses `None` takes its value from a
  generator or from a `default_factory` other than `list`, `set` or `dict`, and no
  `@apply` method sets it.
- **Stored state that breaks a rule:** The state after the last event breaks a
  `post` invariant or a field check.
- **Load at a past version:** `at_version` and `as_of` check the state after the last
  event they apply. A past state that breaks a rule raises, even when the latest
  version passes.
- **Invariant that reads the clock:** A `post` invariant such as "`until` is in the
  future" passes on one day and fails on a later one, with no new event. Move the rule
  to the method that raises the event, or to a `pre` invariant.
- **Event that clears a required link:** An `@apply` method sets the link of a required
  `Reference`, such as `customer_id`, to `None`. `raise_()` now raises
  `ValidationError`, and so does a load of a stream that ends with the link cleared.
  Make the `Reference` optional, or keep the link.
- **New field with a factory on a pruned stream:** A stored snapshot lacks a field whose
  factory is not `list`, `set` or `dict`. Protean discards the snapshot, and the load
  raises `ObjectNotFoundError` because the early events are gone. Give the field a
  constant default, or make it optional with no factory, and set its value from an event.
- **Test that gives incomplete events:** `given(Order, event).process(command)` loads
  the aggregate from the given events. It raises `ValidationError` when they leave a
  required field unset or break a rule. Give events that carry every required field.
- **Value that only the constructor holds:** The constructor gets a value that a `post`
  invariant needs, and the creation event leaves the value out. `raise_()` raises the
  invariant's error at the creation event. Carry the value on the event.
- **Default that fails its own field's check:** A field such as
  `Integer(default=0, min_value=1)` fails when the creation event does not set it.
  Change the default, or carry the value on the creation event. The check reads the
  default in the form `to_dict()` gives it, so `Dict(default=OrderedDict(a=1))` passes.
- **State that needs two events:** An aggregate that is valid only after its second
  event raises at the first one, inside an `atomic_change` block too. Carry the values
  of both events on the creation event.
- **Handler that expects `None`:** An `@apply` method treats `None` in a field with
  a default as "not set yet".
- **Creation handler with a side effect:** `raise_()` runs the first event's `@apply`
  method twice when the aggregate already holds other values, such as an identifier
  passed to its constructor. The first run is on a blank aggregate. Move a side effect,
  such as a counter or a log line, out of the `@apply` method. An event enricher also
  runs twice for an event that this method raises.
- **Creation handler that reads the identifier:** The identifier reads as `None` in
  the first event's `@apply` method until the method assigns it, as on a load. Read
  the identifier from the event.
- **Creation event that sets a status:** On an aggregate from `_create_new()`, the
  status field starts with its default. A creation event that sets a state with no
  transition from the default raises `ValidationError`. Add the transition to the map,
  or remove the default and set the first state in the creation event.
- **Validator that reads other fields:** A `@field_validator` runs on a default with
  no other field in `info.data`, so its result can differ from the constructor's.
  A load from a snapshot runs the validator with the other fields present, so it can
  also differ from a full replay. Carry the value on the creation event.
- **Code that the final check cannot run:** The final check builds a copy of the
  aggregate from its `to_dict()` values and its links. A load and the creation event
  raise when code of the class fails on that copy. The table lists the cases.

| Code of the class | Why the copy fails | Fix |
| --- | --- | --- |
| A `post` invariant that compares an optional field, such as `self.limit < 0` | The field holds `None` and Python raises `TypeError` | Test for `None` first |
| A child entity's `post` invariant that reads a field of `self._root` | `_root` is `None` when the check runs, and Python raises `AttributeError` | Move the rule to an invariant of the aggregate |
| A `post` invariant that reads `_version`, `_events` or a private attribute | The copy holds no events and no private attributes | Read declared fields only |
| An `__init__` with named parameters | The copy passes the stored fields by name, and Python raises `TypeError` for one the signature leaves out | Accept `**kwargs` and pass them to `super().__init__()` |
| A `to_dict()` override that adds a key, or drops a required field or the identifier | The copy refuses the added key or lacks the dropped field. A dropped `HasMany` or `HasOne` field passes | Return the keys of `super().to_dict()` |
| A validator that refuses its own result | The check runs the validator on the value it returned | Accept the result as input |

[`protean upgrade --check`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#old-forms-the-command-only-reports)
reports a declared field that refuses `None`, holds `None` during replay and has no
`@apply` method that assigns it. A required child entity such as `head: OrderItem` is
one such field. The finding has the code `EVENT_SOURCED_FIELD_NOT_APPLIED`.

### Carry the field on the creation event

Before, the event left out `placed_on`, and a rebuilt order held `None` in it:

```

# fragment

class OrderPlaced(Event, part_of="Order"): order_id: Identifier(required=True) customer_name: str

class Order(Aggregate, event_sourced=True): customer_name: str placed_on: datetime.date = field(default_factory=datetime.date.today) retries: int = 3

```
@apply
def placed(self, event: OrderPlaced) -> None:
    self.customer_name = event.customer_name
```

```

After, the event carries `placed_on`, and the `@apply` method sets it and the
identifier. No event needs to carry `retries`, because its default is a constant:

```

import datetime

from protean import Aggregate, Domain, Event, apply from protean.fields import field

domain = Domain(name="Shop")

class OrderPlaced(Event, part_of="Order"): order_id: str customer_name: str placed_on: datetime.date

class Order(Aggregate, event_sourced=True): customer_name: str placed_on: datetime.date = field(default_factory=datetime.date.today) retries: int = 3

```
@classmethod
def place(cls, customer_name: str, placed_on: datetime.date) -> "Order":
    order = cls._create_new()
    order.raise_(
        OrderPlaced(
            order_id=order.id, customer_name=customer_name, placed_on=placed_on
        )
    )
    return order

@apply
def placed(self, event: OrderPlaced) -> None:
    self.id = event.order_id
    self.customer_name = event.customer_name
    self.placed_on = event.placed_on
```

````

### Fix the events already stored

A stored event does not hold the new field. Bump the event's `__version__` and
register an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/#scenario-1-adding-a-new-required-field)
that adds the field to the older version. When a stored event carries the value
and the `@apply` method leaves it out, change only the `@apply` method.

`protean snapshot create --aggregate=Order` replays every stored order. It logs a
warning for each stream that fails the check, with the identifier and the fields.

### Rebuild the snapshots written by 0.18

A snapshot now stores the link of each `Reference`, except a child entity's optional
link to its parent. A snapshot written by 0.18 holds no links. A load from it gives
`None` in an optional link, unless a later event sets it. Protean discards such a
snapshot when the link is required, and replays the stream.

A 0.18 snapshot also holds `None` in an optional field with a default, such as
`limit: int | None = 10`, when no event set the field. A load from it gives `None`,
and a replay of the events gives 10. When a later event's `@apply` method or an
invariant needs the missing value, the load raises.

Run `protean snapshot create --aggregate=Order` for each event-sourced aggregate
that has an optional link or an optional field with a default. The new snapshots
hold the values of a full replay.

### Read an unset `ValueObjectList` as `None`

`to_dict()` returns `None` for a `ValueObjectList` field that holds no value. In 0.18,
it raised `TypeError`. Update code that catches the `TypeError`.

---

## For adapter authors

These changes affect a custom database provider, DAO, event store, broker or cache, and the adapter conformance tests.

| What changed | Error or symptom | Fix |
| --- | --- | --- |
| **A custom cache adapter must define `capabilities`** | `Domain.init()` raises `ConfigurationError` for a cache adapter class that does not define the `capabilities` property. | Add a `capabilities` property that returns `CacheCapabilities.LOCAL` for an in-process cache or `CacheCapabilities.DISTRIBUTED` for a shared one. See [`BaseCache` is replaced by three cache protocols](#basecache-is-replaced-by-three-cache-protocols). |
| **An event store written outside Protean must define `capabilities`** | An event store that subclasses `EventStorePort` and does not define `capabilities` raises `ConfigurationError` naming `capabilities` at `domain.init()`. Creating an instance directly raises `TypeError`. | Define a `capabilities` property that returns the `EventStoreCapabilities` flags the store guarantees. See [What each event store guarantees](https://docs.proteanhq.com/dev/reference/adapters/eventstore/#what-each-event-store-guarantees). |
| **Adapter registries moved to `protean.infra`** | Importing `registry` from `protean.port.provider`, `protean.port.broker`, `protean.adapters.repository` or `protean.adapters.broker` raises `ImportError`. `EVENT_STORE_PROVIDERS` and `CACHE_PROVIDERS` are removed. An unknown name in `[event_store]` or `[caches.<name>]` raises `ConfigurationError` from `Domain.init()`. The unknown-name message reads the same on every port, such as `Unknown database provider 'x'. Available: memory, sqlite.` A database provider class that fails to import gives a message that begins `Failed to load database provider 'x'`. An adapter class with an unimplemented abstract member raises `ConfigurationError` from `Domain.init()` in place of `TypeError`. | Call `register()` on `databases` or `brokers` from `protean.infra`. Register an event store or cache through an entry point in the `protean.event_stores` or `protean.caches` group, as [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) shows. Update code that matches the old texts `Available providers:`, `Broker 'x' is not registered` or `Failed to load provider 'x'`. |
| **Capability flags choose the claim and bounded-delete paths** | The `DAO` service ignores a custom DAO's `_claim`, `_claim_candidates` and `_delete_top` and picks the path from the provider's flags. A flag declared for a DAO class that does not subclass its port raises `ConfigurationError` on the first repository use. | Rename each override to `claim`, `claim_candidates` or `delete_top`, add the `session` first argument, subclass its port and declare its flag, as [Declare capabilities](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#declare-capabilities) shows. A provider that subclasses `SADatabase` directly adds the flags its dialect provider declares. |
| **A claim advances the row's version** | With a custom provider that declares `NATIVE_CLAIM` and a `claim` that leaves `_version` unchanged, a stale outbox worker can release or fail a row another worker holds, and the row can be published twice. | Make the DAO's `claim` add one to `_version` on each claimed row and return the rows with the new value. |
| **`BaseDAO` is split into `DAOPort` and the `DAO` service** | Importing `BaseDAO` from `protean.port.dao` raises `ImportError`. A repository's DAO is the `DAO` service from `protean.infra.dao`, which drops the underscore from `_update_all`, `_delete_all`, `_claim`, `_delete_top`, `_apply_pre_persist_hooks` and `_flush`. | Call the public names and pass `update_all` its values as a dict. Reach the adapter DAO as `dao._adapter`. An adapter author implements `DAOPort` with a `session` first argument and adds `new_session()`, `commit()` and `rollback()` to the provider. |
| **The Unit of Work flushes and commits through the provider** | The Unit of Work calls the provider's `flush(session)`, `commit(session)` and `rollback(session)` and never calls `begin()` on a session. An error other than `ExpectedVersionError` or `ConfigurationError` becomes `TransactionError`. | Define `flush(session)` on the provider when sessions write before commit. Return a session with its transaction open from `get_session()`. Raise `ExpectedVersionError` from `flush` or `commit` for a version conflict. |
| **The `adapter_conformance` pytest plugin is deprecated** | Importing `protean.integrations.pytest.adapter_conformance` emits `RemovedInProtean021Warning`. The suite in `tests/conformance/database/` ignores the plugin's `--db-*` options and runs against the in-memory database. | Remove the `pytest_plugins` line from `conftest.py`. Run `protean test test-adapter --port database --provider <name>` from a source checkout. |
| **The plugin's `--db` options are deprecated** | The plugin's `--db`, `--db-provider`, `--db-uri` and `--db-extra` options are deprecated and are removed in 0.21.0. | Use `--adapter <name>` for `--db` and `--db-provider`, and `--adapter-config '<json>'` for `--db-uri` and `--db-extra`. `--db MARIADB` becomes `--adapter mysql` with a MariaDB URI. |
| **`get_generic_test_dir()` is deprecated** | `protean.testing.get_generic_test_dir()` emits `RemovedInProtean021Warning` on each call and returns `tests/conformance/database/`. It is removed in 0.21.0. | Run `protean test test-adapter --provider <name>` from a source checkout. |
| **`test-adapter` marker names in `--capabilities` are deprecated** | `protean test test-adapter --capabilities` with a marker name such as `basic_storage` emits `RemovedInProtean021Warning`. An unknown name exits 1, and a run where no report row collects a test exits 1. | Pass the port's flag names. `basic_storage` becomes `--capabilities CRUD,FILTER,BULK_OPERATIONS,ORDERING`. |
| **`test-adapter --test-dir` is deprecated** | `protean test test-adapter --test-dir` emits `RemovedInProtean021Warning`. It works for `--port database` until its removal in 0.21.0. | Remove `--test-dir` and run the command from a Protean source checkout. |
| **`BaseCache` is replaced by three cache protocols** | Importing `BaseCache` from `protean.port.cache` raises `ImportError`. `Domain.init()` raises `ConfigurationError` for an adapter that declares `TTL` or `PATTERN_MATCH` without the matching protocol, or that lacks `capabilities` or `config`. On a cache whose adapter does not declare `TTL`, `add()` with an explicit TTL raises `NotSupportedError`, and `add()` without a TTL stores an entry with no expiry. `set_ttl`, `get_ttl`, `count`, `remove_by_key_pattern` and `_get_all` raise `NotSupportedError` on a cache whose adapter does not declare the capability they need. | Rewrite the adapter on `CachePort`, adding `CacheTTLPort` for `TTL` and `CachePatternPort` for `PATTERN_MATCH`. The adapter stores plain dicts under string keys. Call `add()` with a TTL, `set_ttl`, `get_ttl`, `count`, `remove_by_key_pattern` and `_get_all` only on a cache whose adapter declares the capability they need. |
| **A cache adapter's `conn_info` is now `config`** | A cache adapter's constructor takes `(name, domain, config)` and keeps the `[caches.<name>]` table as `config`. Reading `conn_info` on an adapter raises `AttributeError`. | Rename the constructor argument and the attribute to `config`, and leave the table unchanged. Code outside the adapter reads `domain.caches[<name>]._adapter.config`. |
| **A provider's two model builders are now `model_for()`** | Protean no longer calls `construct_database_model_class()` or `decorate_database_model_class()`. A custom database adapter without `model_for()` raises `ConfigurationError` that names `model_for` when the domain loads it. | Replace the two methods with `model_for(entity_cls, model_cls=None)`. Build a model when `model_cls` is `None`, and decorate `model_cls` when it is given. |
| **A provider's model class is typed as `DatabaseModelPort`** | mypy reports an incompatible override on a `dao_for()` typed with `type[BaseDatabaseModel]`, `has no attribute` on a DAO that reads `meta_` through `self.database_model_cls`, and `[arg-type]` or `[union-attr]` on code that assumes an entity. | Annotate `model_cls` as `type[DatabaseModelPort]`. Declare the concrete model class on the DAO (`database_model_cls: type[MyModel]`). Type `from_entity()` as taking `Entity | Projection`, and narrow the result of `to_entity()` with `isinstance()`. |
| **A provider's `_raw()` is now `raw()` on `RawQueryDatabasePort`** | Protean no longer calls a provider's `_raw()`. A provider class that subclasses `RawQueryDatabasePort` without defining `raw()` raises `ConfigurationError` that names `raw` when the domain loads it. | In a provider that declares `RAW_QUERIES`, subclass `RawQueryDatabasePort` and rename `_raw(query, data=None)` to `raw(query, data=None)`. |
| **A provider's `__database__` is now `database_type`** | Protean reads `database_type` on a provider to match a repository or database model registered with `database_type="..."`. A custom provider that sets only `__database__` no longer matches them. | Rename the class attribute `__database__` to `database_type`. Code that reads `__database__` on a provider reads `database_type`. |
| **`BaseLookup` is now `LookupPort`** | Importing `protean.port.dao.BaseLookup` fails. `get_lookup()` raises `NotImplementedError` naming the lookup and the provider when the registered class does not have `LookupPort` in its MRO. | Subclass `LookupPort`. Set `source`, `target` and `database_model_cls` in your base class constructor, and define `process_source()` and `process_target()` if you call them. A subclass of the SQL or Elasticsearch `DefaultLookup` needs no change. |
| **Splitting a filter key uses `split_lookup_key()`** | `BaseProvider._extract_lookup(key)` is gone. | Call `split_lookup_key(key)` from `protean.utils.query` to get the stored name and the lookup name (`"exact"` for a key without `__`). The lookup is the text after the last `__`. Pass the name to the adapter's `get_lookup()` to get the class. |
| **A DAO class receives stored names only** | The `DAO` service translates each name before it calls the adapter's DAO class. The criteria, `F` references, `order_by`, `fields`, `values` and `HoldBack` hold stored names. `_entity_to_dict()` on a database model returns a dict keyed by stored name. | Remove any code in the DAO class that translates a name. In a `to_records()` override, keep the translation, because `fields` holds domain names there. In a `from_entity()` that builds a row from `_entity_to_dict()`, read each value under its stored name. |
| **`REQUIRED_LOOKUPS` moved to `protean.port.dao`, and `validate_lookups()` is gone** | `BaseProvider.REQUIRED_LOOKUPS` and `BaseProvider.validate_lookups()` are gone. Setting `REQUIRED_LOOKUPS` on a provider subclass no longer changes which lookups the registry requires. | Import `REQUIRED_LOOKUPS` from `protean.port.dao`. List the missing lookups with `sorted(REQUIRED_LOOKUPS - set(YourDatabase.get_lookups()))`. |
| **A provider missing a required lookup fails to load** | A provider class that lacks a lookup in `REQUIRED_LOOKUPS`, or registers one as a class that does not subclass `LookupPort`, raises `ConfigurationError` that names the provider and the lookups when the registry loads it. | Register every missing lookup with `@YourProvider.register_lookup`, and make each lookup class subclass `LookupPort`. A provider that implements the port without `RegisterLookupMixin` defines the class method `get_lookups()`. |
| **A custom event store no longer defines `_stream_head_position`** | Protean no longer calls `_stream_head_position` on an event store adapter. Calling it raises `AttributeError`. | Delete `_stream_head_position` from a custom event store. Call `domain.event_store.category_head_position(category)` where code called `_stream_head_position`. |
| **An event store takes `(name, domain, config)` and keeps `config`** | Protean builds an event store with `(name, domain, config)` and the name `default`. A custom event store with the old `(domain, conn_info)` constructor fails when the domain builds it. | Take `(name, domain, config)` in `__init__`, set `self.name`, `self.domain` and `self.config`, and read settings from `self.config` in place of `self.conn_info`. |
| **A custom event store must define `ping()`, `health()` and `get_connection()`** | A custom event store that lacks `ping()`, `health()` or `get_connection()` raises `ConfigurationError` that names the missing methods at `domain.init()`. Creating an instance directly raises `TypeError`. The `/readyz` event store check calls `ping()`. | Define `ping()` to return `True` or `False` without raising. Return `EventStoreHealth(reachable=self.ping(), pool=...)` from `health()`, and the native client or `None` from `get_connection()`. |
| **`BaseEventStore` is removed, and event store adapters implement `EventStorePort`** | Importing `BaseEventStore` from `protean.port.event_store` fails. The adapter no longer has `read`, `append`, `load_aggregate` or `verify`. | Subclass `EventStorePort`, set `name`, `domain` and `config` in `__init__`, and implement `snapshot_streams()`. Call the removed methods on `domain.event_store` ([table](#eventstore-moved-to-proteaninfra)). |
| **The port modules and `protean.infra` declare `__all__`** | A star import from a `protean.port.*` module or `protean.infra` brings in only the names the [export index](https://docs.proteanhq.com/dev/reference/stable-surface/#export-index) lists. Constants such as `DLQ_SUFFIX` and helpers such as `parse_dlq_entry` are left out. | Import such a name by name. |
| **Stream trimming has its own `STREAM_RETENTION` flag** | The `Broker` service skips trimming on a broker without `STREAM_RETENTION`, so an overridden `trim` no longer runs. A broker that declares the flag without subclassing `StreamRetentionPort` raises `ConfigurationError` at `domain.init()`. | Declare `BrokerCapabilities.STREAM_RETENTION`, subclass `StreamRetentionPort` and implement `trim(stream)`. Remove only entries every consumer group has read and acknowledged, and return the count removed. |
| **`BrokerCapabilities.REPLAY` is removed** | A custom broker that declares `BrokerCapabilities.REPLAY` raises `AttributeError` where it reads the removed flag. | Delete `REPLAY` from the broker's capabilities. Dead-letter replay stays under `DEAD_LETTER_QUEUE` through `dlq_replay()` and `dlq_replay_all()`. |
| **Broker `_ensure_group()` is now `create_group()`** | A custom adapter that defines `_ensure_group(group_name, stream=None)` no longer matches the `BrokerPort` hook. | Implement `create_group(stream, consumer_group)`. The stream is the first argument, and both arguments are required. |
| **Broker `_reclaim_idle_pending()` is now `reclaim_idle_pending()`** | A custom adapter that defines `_reclaim_idle_pending()` no longer matches the `BrokerPort` hook `reclaim_idle_pending()`. | Rename the method to `reclaim_idle_pending()` and its `group_name` argument to `consumer_group`. An adapter without pending-message tracking drops the method, because the Port's default returns an empty dict. |
| **Broker `_cleanup_stale_consumers()` and `_mark_subscription_owned()` lose the underscore** | The framework no longer calls `_cleanup_stale_consumers()` or `_mark_subscription_owned()`, so an adapter override of either one stops running. | Rename the overrides to `remove_stale_consumers(stream, consumer_group, current_consumer)` and `mark_subscription_owned(stream, consumer_group)`. |
| **Broker `conn_info` is now `config`** | A custom broker adapter that reads `self.conn_info` raises `AttributeError`. | Take `config` in `__init__` in place of `conn_info`, and read the settings from `self.config`. |
| **Dead letter queue operations move to `DeadLetterQueuePort`** | A broker that declares `BrokerCapabilities.DEAD_LETTER_QUEUE` or `ENTERPRISE_STREAMING` and does not subclass `DeadLetterQueuePort` raises `ConfigurationError` at `domain.init()`. The message names any missing DLQ methods. | Subclass `DeadLetterQueuePort` from `protean.port.broker` and implement `dlq_list`, `dlq_get`, `dlq_replay`, `dlq_replay_all`, `dlq_purge`, `dlq_trim` and `dlq_depth`. A broker without the capability drops its `_dlq_*` methods. |
| **`BaseBroker` is removed, and broker adapters implement `BrokerPort`** | Importing `BaseBroker` or `OperationState` from `protean.port.broker` raises `ImportError`. `has_capability()`, `has_all_capabilities()` and `has_any_capability()` on a broker raise `AttributeError`. | Test `flag in broker.capabilities` for one flag or all flags of a set, and `broker.capabilities & flags` for any of them. A custom broker subclasses `BrokerPort` and sets `name`, `domain` and `config` in its own `__init__`. |
| **A custom database adapter receives a set as a sorted list** | A custom database adapter receives the value of a `set[T]` field as a sorted `list` on save, in `update_all()` and as a filter value. An item `-0.0` arrives as `0.0`. | Accept a `list` where the adapter accepted a `set`. Return stored items as a `list` or a `set`. Save again each record the adapter stored as an ordered list. |
| **The broker conformance suite drops its capability markers** | The `basic_pubsub`, `simple_queuing`, `reliable_messaging`, `ordered_messaging` and `enterprise_streaming` pytest markers are gone. The suite lives in `tests/conformance/broker/`, and each test names the `BrokerCapabilities` flag it needs. | Remove these markers from a custom broker's own tests, and select tests by capability flag. |
| **The database conformance suite drops its capability markers** | The suite no longer uses the `atomic_transactions`, `raw_queries`, `schema_management`, `native_json` and `native_array` markers. It lives in `tests/conformance/database/`, and a test that needs capability flags names them with `requires` or `requires_any`. | A custom suite that `protean test test-adapter --test-dir` runs keeps its markers, because that path selects tests by marker until its removal in 0.21.0. When you move the suite off `--test-dir`, replace the markers with `requires` or `requires_any` and the capability flags. |```
````
