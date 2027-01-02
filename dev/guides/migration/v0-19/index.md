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

1. **Run `protean upgrade` on your source.** `protean upgrade <path>` rewrites the 0.18 forms, such as field functions, and prints a finding for each rewrite to review. The [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md) lists the rewrites. The command also rewrites element decorators and `register()` options to class statements, and lists each [form it leaves unchanged](https://docs.proteanhq.com/dev/reference/cli/upgrade/#forms-the-rewrite-leaves-unchanged). Change each listed form by hand, because [the element decorators are removed](#the-element-decorators-are-removed) and code that uses them no longer loads. Then run `protean upgrade --check <path> --domain <module>` for the readiness checks. The command moves [stored names, table names and SQL indexes](#stored-names-table-names-and-sql-indexes-move-to-a-database-model) to database models. It reports the first three of these database changes, the first one only for a class that lists `BaseProvider` as a base. It rewrites none of them, so fix each one by hand:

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

   - [`referenced_as` is removed](#referenced_as-is-removed)
   - [Outbox claim order](#outbox-claim-order)
   - [Outbox rows wait for their partition key's earlier rows](#outbox-rows-wait-for-their-partition-keys-earlier-rows)
   - [Event-sourced commits on an own-connection event store](#event-sourced-commits-on-an-own-connection-event-store)
   - [The processed-message marker stores unsent messages](#the-processed-message-marker-stores-unsent-messages)
   - [The outbox and the processed-message marker store a text `id`](#the-outbox-and-the-processed-message-marker-store-a-text-id)
   - [SQL Server stores a `datetime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2)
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
   - [Convert the column of a field typed by a `type` statement](#convert-the-column-of-a-field-typed-by-a-type-statement)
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
   - [An `integer` identity is an `int`](#an-integer-identity-is-an-int)
   - [A child with a `Reference` to another class gains a parent link](#a-child-with-a-reference-to-another-class-gains-a-parent-link)
   - [A `float` or `int` field rejects a boolean](#float-and-integer-fields-reject-a-boolean)
   - [`datetime` fields hold UTC-aware values](#datetime-fields-hold-utc-aware-values)
   - [`time` fields refuse a UTC offset](#time-fields-refuse-a-utc-offset)
   - [A `str` or collection field refuses an empty value](#a-str-or-collection-field-refuses-an-empty-value)
   - [Event handler and projector categories get the domain prefix](#event-handler-and-projector-categories-get-the-domain-prefix)
   - [Elasticsearch prefixes a database model's `schema_name`](#elasticsearch-prefixes-a-database-models-schema_name)
   - [A Unit of Work refuses the work of another domain](#a-unit-of-work-refuses-the-work-of-another-domain)
   - [A load checks every stored value](#a-load-checks-every-stored-value)
   - [A child with `via` stores one link to its parent](#a-child-with-via-stores-one-link-to-its-parent)
   - [An event-sourced rebuild checks the state after the last event](#an-event-sourced-rebuild-checks-the-state-after-the-last-event)
   - [Generated child methods and `ValueObjectFromEntity` are removed](#generated-child-methods-and-valueobjectfromentity-are-removed)
   - [The `ValueObject` field is removed](#the-valueobject-field-is-removed)
   - [Replace a unique list or set field in an existing table](#replace-a-unique-list-or-set-field-in-an-existing-table)
   - [The type-named field functions are removed](#the-type-named-field-functions-are-removed)

1. **Check the change tables.** Each row under [Changes](#changes) names what changed, the error or symptom you see, and the fix.

## Changes

### Persistence

| What changed                                                                             | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ---------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **A Unit of Work commits only under the domain it started in**                           | `commit()` and `rollback()` of a Unit of Work raise `TransactionError` while another domain's context is active. A `with UnitOfWork():` block raises the same error when it ends inside another domain's context.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Commit or roll back under the domain context the Unit of Work started in. Run the other domain's work after the Unit of Work ends.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **SQL Server indexes refuse an unbounded key column**                                    | On SQL Server, an index whose key column maps to a `max`, `TEXT`, `NTEXT`, `IMAGE` or `XML` type raises `IncorrectUsageError` on the first repository access, in `protean db setup`, and in `protean schema render --indexes` for `mssql`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Give the field a `max_length`, or remove the index. A `max` or `XML` column can move to `include=`. The [key column rules](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#string-columns-used-as-keys) name the types that `include=` refuses too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A range filter or a sort on a `Decimal` field raises on Elasticsearch**                | `gt`, `gte`, `lt`, `lte`, `order_by()` and `delete_top()` on a `Decimal` field raise `IncorrectUsageError`. A projection that names the field in its `order_by` option raises it when a read loads records and on the save of a new record. A rebuild then deletes the projection's records and skips those events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Map the field to `Double()` in a [custom model](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#custom-elasticsearch-model), which compares about 16 significant digits. Then [recreate the index and reindex](#reindex-an-elasticsearch-index). For a projection, do both before a rebuild, or remove the field from `order_by`. When the model renames the field, as `amount = "price_net"` does, subclass `ElasticsearchModel` to add `price_net = Double()`. [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) lists the calls that raise.                                                                                                                                                                                                                                                                                                                                                         |
| **Elasticsearch schema commands cover the outbox and skip abstract elements**            | The Elasticsearch provider's `drop_schema()` and `clear()` delete and empty the outbox and `processed_message` indexes. `create_schema()`, `clear()` and `drop_schema()` skip abstract aggregates, entities and projections.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Delete by hand any index an earlier `create_schema()` made for an abstract element. Check tests that call `clear()` or `drop_schema()` with the outbox on.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **`protean db setup-outbox` and `Domain.setup_outbox()` are removed**                    | `protean db setup-outbox` exits with "No such command". `Domain.setup_outbox()` and `InfrastructureManager.setup_outbox()` raise `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Run [`protean db setup`](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-setup) or call `domain.setup_database()`. On a database under migrations, run `protean db migrate` and `protean db upgrade`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A standard repository on an event-sourced aggregate raises**                           | Registering a standard repository for an event-sourced aggregate raises `IncorrectUsageError` with code `USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE`. It raises at registration when the aggregate is already event sourced, and at `domain.init()` otherwise.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Declare the repository as a subclass of `EventSourcedRepository` with the aggregate as `part_of`. `domain.repository_for()` then returns an instance of it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A save inside `atomic_change` raises**                                                 | `repository.add()`, `DAO.save()`, `DAO.save_if_absent()`, `DAO.update()` and `UnitOfWork.commit()` raise `IncorrectUsageError` for an aggregate with an open `atomic_change` block, and for its child entities. They also raise inside [some invariants](https://docs.proteanhq.com/dev/reference/guarantees/#no-save-inside-an-open-change) that a change to the aggregate runs. No row or event is written.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Move the save or the commit after the `atomic_change` block, and out of the invariant into the code that changes the aggregate. Check aggregate enrichers and `@apply` handlers that save the aggregate, because Protean runs both inside a block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A lost `save_if_absent` key with events raises on the memory adapter**                 | On the memory adapter, a `save_if_absent()` inside a Unit of Work whose unique key another session took raises `ExpectedVersionError` at the next flush when the aggregate holds events. The Unit of Work rolls back.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Catch `ExpectedVersionError` for a lost unique key too, and stop looking for such a row in `dropped_rows`. See [Conflicts at commit](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#conflicts-at-commit).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **An `update_all` over a changed row raises on the memory adapter**                      | On the memory adapter, a flush or commit raises `ExpectedVersionError` when another session deleted or changed a row that `update_all()` or `DAO.claim()` wrote inside a Unit of Work.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Catch `ExpectedVersionError` for a changed row too. See [Conflicts at commit](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#conflicts-at-commit).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`QuerySet.raw()` binds `data` on SQLAlchemy and rejects it on the memory adapter**     | The SQLAlchemy adapter binds the `data` of `QuerySet.raw(query, data)` to the query's named placeholders. The memory adapter raises `NotSupportedError` for non-empty `data`. Both raise `IncorrectUsageError` when `data` is neither `None` nor a mapping.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Pass `data` as a dict that maps placeholder names to values, or drop the argument. On the memory adapter, drop a non-empty `data`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A chained query call keeps the limit as it was set**                                   | `filter()`, `exclude()`, `order_by()`, `offset()` and `only()` keep a `None` or 0 limit. `limit(None).filter(...)` returns every match, at most 10000 on Elasticsearch, and `delete()` on that query removes every match.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Call `limit()` with a number where code relied on the default limit after `limit(None)`. Call `limit(None)` to fetch every record where code chained a call after `limit(0)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A unique field with a stored name rejects a duplicate**                                | Adding a second aggregate with a taken value in a `unique=True` field that has a [stored name of its own](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns) raises `ValidationError` keyed on the field name, on [every provider](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). In 0.18, with `referenced_as`, SQL databases raised `TransactionError`, and memory and Elasticsearch stored the duplicate.                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Catch `ValidationError` in place of `TransactionError` to detect a duplicate. Expect it on the second save in tests on the memory and Elasticsearch providers.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Deleting an absent cache or database raises `KeyError`**                               | `del domain.caches[name]` or `del domain.databases[name]` for a name that is not configured raises `KeyError` naming the key.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Use `pop()` with a default, as in `domain.caches.pop("reporting", None)` or `domain.databases.pop("analytics", None)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`setup_database` creates the tables of an event store that manages its schema**        | `domain.setup_database()`, `protean db setup`, `domain.truncate_database()` and `protean db truncate` create the tables of an event store that declares `EventStoreCapabilities.SCHEMA_MANAGEMENT`. `domain.drop_database()` and `protean db drop` drop them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Remove calls to the event store's `create_schema()` or `drop_schema()` that ran next to these commands. The memory and Message DB stores need no change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Provider capability helpers removed**                                                  | `has_capability`, `has_all_capabilities` and `has_any_capability` are gone from providers, and Protean calls no override of them. A built-in provider's `capabilities` holds extra flags, so `==` against a convenience set such as `DatabaseCapabilities.IN_MEMORY` is false.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | [Test flags](https://docs.proteanhq.com/dev/reference/adapters/database/#checking-capabilities-at-runtime) with `in` for all of a set and `&` for any of a set, as in `DatabaseCapabilities.RAW_QUERIES in provider.capabilities`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`outside_uow()` returns a new DAO**                                                    | `dao.outside_uow()` returns a new DAO and leaves the DAO it is called on unchanged. Later operations through `repo._dao` join the active Unit of Work.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Keep the [returned DAO](https://docs.proteanhq.com/dev/reference/adapters/database/#outside-the-unit-of-work): `dao = repo._dao.outside_uow()`. A chained call such as `repo._dao.outside_uow().get(identifier)` needs no change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A save through `outside_uow()` stays out of the Unit of Work**                         | Inside a Unit of Work, the commit does not store the events of an aggregate saved through the DAO that `outside_uow()` returns.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Save the aggregate with `repo.add()` inside the Unit of Work when it must store the events. See [Work outside the Unit of Work](https://docs.proteanhq.com/dev/reference/adapters/database/#outside-the-unit-of-work).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A PostgreSQL claim inside a Unit of Work changes the held aggregate**                  | On PostgreSQL, `DAO.claim()` inside a Unit of Work writes the claimed values to the instance the Unit of Work holds and returns it. In 0.18, `_claim()` returned a new instance. The claim can [leave out a held aggregate's row](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#claims-in-a-unit-of-work).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Remove code that copies the claimed values to the held instance. Claim through `repo._dao.outside_uow()` to get new instances in a claim that commits on its own.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A provider's `is_alive()` is now `ping()`**                                            | Calling `is_alive()` on a provider raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Call `ping()`, as in `domain.databases["default"].ping()`. A custom provider renames its method. `is_alive()` on a process or a thread is unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A provider's `_data_reset()` is now `clear()`**                                        | Calling `_data_reset()` on a provider raises `AttributeError`. `DomainFixture` and the `test_domain` fixture call the new name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Call `clear()` on each database in `domain.databases.values()`. A custom provider renames its method.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A provider's `_create_database_artifacts()` is now `create_schema()`**                 | Calling `_create_database_artifacts()` on a provider raises `AttributeError`. `domain.setup_database()` calls `create_schema()` and skips an override under the old name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Rename a custom provider's override to `create_schema()`. Call `domain.setup_database()` in place of the method on a provider.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A provider's `_drop_database_artifacts()` is now `drop_schema()`**                     | Calling `_drop_database_artifacts()` on a provider raises `AttributeError`. `domain.drop_database()` calls `drop_schema()` and skips an override under the old name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Rename a custom provider's override to `drop_schema()`. Call `domain.drop_database()` in place of the method on a provider.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A provider's `get_dao()` is now `dao_for()`**                                          | Calling `get_dao()` on a provider raises `AttributeError`. The repository calls `dao_for(entity_cls, model_cls)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Rename a custom provider's `get_dao` to `dao_for` and its second argument to `model_cls`. Call `dao_for()` where code called `get_dao()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A provider's `pool_stats()` is now `health().pool`**                                   | Calling `pool_stats()` on a database raises `AttributeError`. A custom database adapter must implement `health()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Read `domain.databases[name].health().pool`, whose keys the [service table](https://docs.proteanhq.com/dev/reference/adapters/database/#database-service) lists. It is `None` for a database without a pool. A custom adapter implements `health()` and returns a `DatabaseHealth`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A provider's `conn_info` is now `config`**                                             | Reading `conn_info` on a database raises `AttributeError`. On Elasticsearch, `database_uri` in `domain.config` keeps the JSON string you configured after `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Read `domain.databases[name].config`. Parse an Elasticsearch `database_uri` string with `json.loads()` before you read `hosts`. A custom provider takes `(name, domain, config)` and keeps the table as `config`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Event store `_write` is now `write_message`**                                          | Calling `_write` on an event store adapter raises `AttributeError`. With a SQL event store that shares the `default` database, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Call `write_message` with the same arguments, and rename the method in a custom event store. Handle a `None` return from `write_message`, `append` or `domain.process()` inside a Unit of Work.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Reading one stream uses `get_stream_messages`**                                        | Calling `_read` on an event store adapter raises `AttributeError`. A custom event store must implement `get_stream_messages`, `get_category_messages` and `get_all_messages`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Replace `_read("user-1", ...)` with `get_stream_messages(stream_name, position=0, limit=1000)`. The read includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Reading a category uses `get_category_messages`**                                      | A read of category `user` on the memory store no longer returns the rows of `poweruser-1`. The memory store raises `NotSupportedError` when `consumer_group_member` or `consumer_group_size` is given.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Replace `_read("user", ...)` with `get_category_messages(category, position=0, limit=1000)`. The read pages by `global_position` and includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Reading the whole store uses `get_all_messages`**                                      | Calling `_read("$all")` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Call `get_all_messages(position=0, limit=1000)`. It takes no stream name, pages by `global_position` and includes the row at `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **The last message has one method per scope**                                            | Calling `_read_last_message(stream_name)` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Call `get_last_stream_message("user-1")` for a stream, `get_last_category_message("user")` for a category, or `get_last_message()` for `$all`. Each returns the raw row with the highest position, or `None`. A custom event store implements all three.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Event store `_stream_identifiers` is now `stream_ids`**                                | Calling `_stream_identifiers(category)` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Call `stream_ids(category)` on the adapter, and rename the method in a custom event store. It returns the ID part of each stream in the category.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Event store `_data_reset` is now `clear`**                                             | A test fixture that calls `_data_reset()` on the event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Call `domain.event_store.clear()`. `DomainFixture` already calls it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **`MessageDBStore.client` is now `get_connection()`**                                    | Reading `client` on the Message DB store raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Call `domain.event_store.get_connection()`. It returns the same `MessageDB` client and opens the connection pool on first use.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **`EventStore.read` takes `limit` and no longer takes `sql`**                            | `domain.event_store.read()` raises `TypeError` on the old row-count keyword. A positional call such as `read("user-1", None, 5)` now passes `None` as `position`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Pass `position` and `limit` by keyword: `domain.event_store.read("user-1", position=5, limit=20)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`stream_head_position` is now `category_head_position`**                               | Calling `stream_head_position` on the event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Call `domain.event_store.category_head_position(category)`. It returns `-1` for an empty category, and accepts `$all` and a stream name such as `user-1`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`EventStore` moved to `protean.infra`**                                                | Importing `EventStore` from `protean.adapters.event_store` fails. `domain.event_store` has no `store` property. `BaseEventStore._last_event_of_type` and `BaseEventStore._events_of_type` are removed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Import `EventStore` from `protean.infra`. Call each method you called on `domain.event_store.store` on `domain.event_store` itself, and call `clear()` in place of `_data_reset()`. The [call table](#event-store-calls-before-and-after) maps each call. To find the events of one type, call `domain.event_store.read_all(stream)` and filter on `message.metadata.headers.type`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A memory event store row carries `time` as a `datetime`**                              | A raw row from the memory event store carries `time` as a `datetime`, as on Message DB. `datetime.fromisoformat(row["time"])` raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Use `row["time"]` directly.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A memory event store write survives a Unit of Work rollback**                          | On the memory event store, a message appended inside a Unit of Work that then raises [stays in the store](https://docs.proteanhq.com/dev/reference/guarantees/#event-store-exceptions). A test that counts events or commands after a rollback counts them too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Change the expected count to the one Message DB gives. Read rows through `domain.event_store._adapter` with `get_stream_messages`, `get_category_messages` or `get_all_messages`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Import `CausationNode` from `protean.infra`**                                          | Importing `CausationNode` from `protean.port.event_store` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Import `CausationNode` from `protean.infra`. Its fields do not change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Import `IntegrityReport` and `IntegrityViolation` from `protean.infra`**               | Importing `IntegrityReport` or `IntegrityViolation` from `protean.port.event_store` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Import both from `protean.infra`. Call `domain.event_store.verify()` to run the check.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Causation tracing and `verify()` are no longer adapter methods**                       | Calling `trace_causation`, `trace_effects`, `build_causation_tree` or `verify` on an event store adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Call the method on `domain.event_store`. For another adapter, call `integrity.verify(adapter)` or `causation.build_causation_tree(adapter, correlation_id)` from `protean.infra`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **The `VERIFY_*` constants are now `ViolationKind`**                                     | The six `VERIFY_*` constants on the event store adapter class are gone. `IntegrityViolation.kind` is a `ViolationKind` member, which equals the old string.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Compare `violation.kind` with a `ViolationKind` member from `protean.infra`, such as `ViolationKind.POSITION_GAP`. A comparison with a plain string such as `"position_gap"` keeps working.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`verify()` leaves snapshots out of its counts**                                        | On the memory and Message DB event stores, `message_count` and `stream_count` leave out snapshot streams, in `IntegrityReport` and in the output of `protean eventstore verify`. Both numbers drop on a store that holds snapshots.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Lower the expected counts in a test or script that compares them. The [command reference](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#output) says what each count covers.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`build_causation_tree` writes `time` in ISO 8601**                                     | When a row's `time` is a `datetime`, `CausationNode.time` reads `2026-04-01T12:00:00+00:00` in place of `2026-04-01 12:00:00+00:00`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Update code that compares `time` with a hard-coded string. `datetime.fromisoformat()` reads both forms.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **The database port is named Database**                                                  | An old import path such as `protean.port.provider` raises `ImportError`. A renamed option such as `provider=` raises `ConfigurationError` that names its replacement. `domain.providers` and `meta_.provider` raise `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Rename `provider=` to `database=` on aggregates, projections and subscribers, `database=` to `database_type=` on repositories and database models, and imports and classes by the [rename table](#database-names-before-and-after).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **`BaseDatabase` is removed, and `domain.databases[name]` returns a `Database` service** | Code that reads an adapter member such as `_engine`, `create_schema()`, `managed` or `owns()` through `domain.databases[name]` fails. Importing `BaseDatabase` raises `ImportError`. `domain.init()` raises `ConfigurationError` for an adapter that declares `RAW_QUERIES` or `SCHEMA_MIGRATIONS` and does not subclass the [matching sub-protocol](https://docs.proteanhq.com/dev/reference/adapters/database/#checking-capabilities-at-runtime).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Use the members of the [`Database` service](https://docs.proteanhq.com/dev/reference/adapters/database/#database-service), such as `get_connection()`, and `get_connection().get_bind()` for the SQLAlchemy engine. Call `domain.setup_database()` or `domain.drop_database()` in place of `create_schema()` and `drop_schema()`. Replace `isinstance(domain.databases[name], SADatabase)` with a capability check such as `DatabaseCapabilities.SCHEMA_MIGRATIONS in domain.databases[name].capabilities`. A custom adapter subclasses `RegisterLookupMixin` and `DatabasePort`, or the sub-protocol for each capability it declares, and sets `name`, `domain` and `config`. An adapter with schema migrations subclasses `SchemaMigrationDatabasePort`, renames `_schema_migrator()` to `schema_migrator()` and implements the `metadata` property. Adapter code calls `owns(domain, name, cls)` from `protean.infra.database` in place of `self.owns(cls)`.                         |
| **An entity takes no `database` option**                                                 | `database=` or `provider=` on an entity raises `ConfigurationError` at class creation. Reading an entity's `meta_.database` before `domain.init()` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Remove `database=` and `provider=` from each entity. Set `database` on the aggregate only. `domain.init()` gives the entity its aggregate's database.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **The table name is set on a database model**                                            | `schema_name=` on an aggregate, entity or projection raises `ConfigurationError` at class creation. `meta_.schema_name` holds the name derived from the class name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves `schema_name=` from the element to a database model. Read the table name from `domain.repository_for(Order)._dao.schema_name`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Raw SQL indexes are declared on a database model**                                     | An `Index.from_sql(...)` entry in the `indexes` of an aggregate, entity or projection raises `IncorrectUsageError` at registration. A portable `Index(...)` on a database model raises the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Run [`protean upgrade`](#stored-names-table-names-and-sql-indexes-move-to-a-database-model), which moves each `Index.from_sql(...)` entry to the `indexes` of the element's database model. Keep portable `Index(...)` entries on the element.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A child links to one field of its parent**                                             | Loading an aggregate raises `ValidationError` when both links of a stored child hold its identifier, because [one field of a parent holds a child](https://docs.proteanhq.com/dev/reference/fields/association-fields/#customizing-foreign-keys-with-via). In 0.18, two `HasMany(...)` or `HasOne(...)` fields could hold one child.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | In each such row, set the link of one field to `NULL`, as described for [a child with `via`](#a-child-with-via-stores-one-link-to-its-parent).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A loaded child links to the loaded parent object**                                     | A child loaded with its aggregate holds the [loaded parent](https://docs.proteanhq.com/dev/reference/fields/association-fields/#loaded-parent) in its parent field, so a change through `comment.post` changes `post`. A child invariant that reads a parent field runs on load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Check code that changes a loaded child's parent link and expects the parent to stay as it was.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A loaded single child is unchanged**                                                   | Saving a loaded aggregate that has a single child field, such as \`badge: Badge                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | None`, no change and no raised event [writes nothing](https://docs.proteanhq.com/dev/reference/fields/association-fields/#saving-child-entities) and leaves `\_version\` as it was.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A child with `via` stores one link to its parent**                                     | A child held through a `via` link, such as `writer_uuid`, no longer gets the default link, such as `writer_id`, unless another field of the same parent links through that name. A query that names the dropped field raises `KeyError`, `post.writer_id` raises `AttributeError`, `Post(writer_id=...)` raises `ValidationError`, and an `Index` or a rename that names it raises `IncorrectUsageError`. A SQLAlchemy model that declares `writer_id = sa.Column(sa.String)` raises `IncorrectUsageError` too, unless the child has another field or attribute named `writer_id`. When no other field of the parent holds the child, a parent assigned to `post.writer` or passed to `Post(writer=...)` writes `writer_uuid`. See [Customizing Foreign Keys with `via`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#customizing-foreign-keys-with-via) for a parent with two such fields and for assigning `None`. | Read and filter on the `via` field. When the child has no other link and no field or attribute named `writer_id`, a query keeps [the default name](https://docs.proteanhq.com/dev/reference/fields/association-fields/#link-name-in-a-query). Remove the old field from indexes and database models. To set the column type of the link, declare the `via` field on the database model. On a SQL database, drop the old column from the child's table, as in `ALTER TABLE post DROP COLUMN writer_id`. Keep the column when another field of the same parent links through it. In that case, a stored row can hold the identifier in both columns, and loading its parent raises `ValidationError`. Decide for each such row which field holds the child, because a child added through the `via` field and a child moved out of it look the same. Set the default column to `NULL` when the `via` field holds the child. Set the `via` column to `NULL` when the other field holds it. |
| **Adding or removing a child of a list field advances the version**                      | A save of a state-stored aggregate that only adds or removes children of a list field [advances `_version`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#saving-child-entities) and refreshes its `timestamp(on="save")` fields. When two callers each add or remove a child, the second save raises `ExpectedVersionError`, where 0.18 could store both. With `fact_events=True`, such a save raises a fact event, also when the method raises an event of its own.                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Command and event handlers retry the conflict by default. Elsewhere, load the aggregate again and repeat the change when `ExpectedVersionError` is raised. Check that consumers of the fact events accept the additional events.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A save removes children from a list field before it writes edited ones**               | A save of a child list field [deletes, then edits, then adds](https://docs.proteanhq.com/dev/reference/fields/association-fields/#order-of-writes-in-a-list). An edited child can take a `unique=True` value from a child that the save deletes from the same field of the same parent object, where 0.18 raised on a SQL database. A child edited and assigned again is saved once. On a SQL database, an edited child that takes a value from a later child raises the unique-constraint error, where 0.18 could store both. When the unique field holds a value object, the save raises `ValidationError` on every database.                                                                                                                                                                                                                                                                                                             | Merge the two saves if your code saves the removal first to free the value for a child in the same field of the same parent object. Otherwise, keep the two saves. When an edited child takes a value from a later child, change the later child and save the aggregate, then change the other child and save again.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A save no longer changes a sibling's link before it deletes a child of a list field**  | This applies when you added a foreign key from a child in a list field to another child of the field, such as from `chair.next_id` to `chair.id`, or to an entity stored under that child. A save that removes a child and changes an edited child's link to it raises the foreign key error, or `ObjectNotFoundError` with [`ON DELETE CASCADE`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#foreign-keys-you-add). In 0.18, the save stored both changes. With `ON DELETE SET NULL`, it still does.                                                                                                                                                                                                                                                                                                                                                                                                               | Change the link and save the aggregate, then remove the child and save again. On PostgreSQL, you can keep one save when the constraint has no `ON DELETE` action. Make the constraint deferred, as in `ALTER TABLE chair ALTER CONSTRAINT chair_next_id_fkey DEFERRABLE INITIALLY DEFERRED`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A fact event holds the stored timestamps of child entities**                           | The fact event of a state-stored aggregate holds the stored timestamps of its child entities. In 0.18, a new child held `None` in these fields, and an edited child held the time of its previous save. The save does not store a change that an [event enricher](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entities-in-a-fact-event) makes to a child entity. When the save of a child or the enricher raises, no fact event is stored for that save.                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove code in a fact event consumer that expects `None` or the previous value in these fields. Move a change to a child entity out of an event enricher into the method that changes the aggregate. When the save of a child entity or the enricher raises, repeat `repository.add()` with the same object to raise the fact event.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A projection's `order_by` option sorts its queries**                                   | A projection query with no `order_by()` call sorts by the projection's `order_by` option. `domain.init()` raises `IncorrectUsageError` for a [value it refuses](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection), such as a string, an unknown name, or a value object, `list` or `dict` field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Remove the option, or call `order_by()` on a query that needs another order. Pass a tuple, such as `order_by=("n",)`, in place of a string. For a value object field, name one of its attributes by its path, such as `address__street`. Add the identifier as the last key, such as `order_by=("status", "id")`, to page through the rows in a stable order.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **An in-place change to a `list` or `dict` field is saved**                              | On an aggregate or entity, an [in-place change](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) such as `order.tags.append("rush")` is stored by the next save, and raises `ValidationError` when it breaks a field rule or an invariant. An invariant that makes such a change on every run hits Python's recursion limit. `type(order.tags) is list` returns `False`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Wrap a series of changes that passes only as a whole in `atomic_change`. Move an in-place change out of an invariant into the method that changes the aggregate. Use `isinstance()` in place of `type(...) is list` or `type(...) is dict` checks on these fields.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **An in-place change to a set field or to a projection field is saved**                  | An [in-place change](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) to a `set` field of an aggregate or entity, or to a list, dict or set field of a projection, is stored by the next save. It raises `ValidationError` when it breaks a field rule, a `frozen` flag or an invariant. A call that leaves the value equal, such as `add()` of an item the set holds, also marks the element changed, and a frozen field refuses it. The exception is `setdefault()` with a key the dict holds. A `set` change outside an `@apply` method of an event-sourced aggregate raises `IncorrectUsageError`. An invariant that makes such a change on every run hits Python's recursion limit. `type(order.labels) is set` returns `False`. A changed copy of a projection no longer marks the original changed.                                                                                               | On an aggregate or entity, wrap a series of changes that passes only as a whole in `atomic_change`. On a projection, build the final value and assign it once. Move an in-place change out of an invariant into the method that changes the aggregate. On an event-sourced aggregate, raise an event and change the set in its `@apply` method. Use `isinstance()` in place of `type(...) is set`, `type(...) is list` or `type(...) is dict` checks on these fields.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A failed write undoes the changes of its `pre` invariants**                            | When a write to an aggregate or its child entity fails a check, Protean also [undoes the changes](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#failed-writes) that an `@invariant.pre` method made for that write. For a failed change to a child list, it undoes the changes of an `@invariant.post` method too. It discards the events raised on the aggregate during the write, unless a `post` invariant saved the aggregate in that write and the save was not rolled back before the write failed.                                                                                                                                                                                                                                                                                                                                                                                                         | Make a change or raise an event that must outlast a failed write in a separate step before that write.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A failed constructor restores the children passed to it**                              | When a constructor of an aggregate or entity raises, each child passed to it [gets back its earlier state](https://docs.proteanhq.com/dev/reference/fields/association-fields/#failed-constructor), so a child of another aggregate stays with that aggregate. In 0.18, the child could point to the refused parent. A later `ValidationError` from an invariant of that child has the name of the aggregate's class as its `location`, where 0.18 could give the child's class.                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Remove code that adds the child back to its aggregate after a failed constructor. Check for the aggregate's name where code reads the `location` of such an error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A shallow copy of an aggregate has its own state and events**                          | On a copy from `copy.copy(order)` or `order.model_copy()`, a write that breaks an invariant raises `ValidationError`. A write to a simple field, an event raised or a list call on the copy no longer reaches `order`. The copy [shares the child entities](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#shallow-copy-of-an-aggregate) of `order`, and adding one to the copy raises `IncorrectUsageError`. Removing one from the copy can clear its link to `order`, and the next save of `order` stores that.                                                                                                                                                                                                                                                                                                                                                                                                   | Change `order` itself, and raise its events on it, where the code relied on the copy to do so. Use `copy.deepcopy(order)` when the code changes children, removes them, or raises events through them on the copy. Wrap a series of writes to the fields of the copy that passes only as a whole in `atomic_change(copy)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A shallow copy of a child entity belongs to no aggregate**                             | On a copy from `copy.copy(item)` or `item.model_copy()`, an assignment runs the invariants of the item and [skips those of the aggregate](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#shallow-copy-of-a-child-entity). `atomic_change(order)` does not defer them, and `self._owner` is `None`, so an invariant that reads `self._owner.status` raises `AttributeError`. An `@apply` method that assigns fields of a copy one at a time raises `ValidationError` when a value in between breaks an invariant, also on replay, so an event stream that loads in 0.18 can fail to load. `raise_()` on the copy raises `ConfigurationError`. Adding a child of `item` to the copy raises `IncorrectUsageError`.                                                                                                                                                                                                     | Change `item` itself where the code relied on the invariants of `order`. In an `@apply` method, assign the fields on `item`, or pass values that are valid only together in one call, such as `item.model_copy(update={"low": 10, "high": 20})`. Raise the event on `item` or on `order`. When `order` is not event-sourced, use `copy.deepcopy(item)` for a copy whose children the code changes. That copy belongs to a copied aggregate.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`model_copy(update=...)` refuses a `HasOne` or `HasMany` field**                       | `order.model_copy(update={"lines": [...]})` raises `IncorrectUsageError` when `lines` is a child entity field, for a shallow and a deep copy of an aggregate or entity. In 0.18, the copy kept the old children. An `@apply` method raises it too, also on replay, so an event stream that loads in 0.18 can fail to load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Remove the field name from `update`. Then assign the field on the copy, as in `copied.lines = [...]`, or call `copied.lines.append(new_line)`. To keep or change existing children on the copy of an aggregate that is not event-sourced, use `copy.deepcopy(order)` and build the list from its children, as in `copied.lines = [*copied.lines, new_line]`. Pass the children of a `frozen` field when you construct the object. In an `@apply` method, change the children on `self`, or give new children to a shallow copy of an entity that the aggregate holds. Outside an `@apply` method of an event-sourced aggregate, raise an event and change the children in its `@apply` method. [Copies with `update`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#copies-with-update) lists the copies that refuse a change.                                                                                                                                 |
| **A field typed by a `type` statement gets a typed column**                              | In 0.18, a field whose type is a [`type` statement](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types), such as \`starts_at: Moment                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | None`with`type Moment = datetime`, had a text column. It gets the column of the statement's value, a value object gets one column for each of its fields, and the Elasticsearch mapping changes the same way. An existing table or index stays as it is. `IncorrectUsageError`is raised for a`type`statement that comes after the Pydantic model whose field an element inherits, and for a plain mixin's field with a`type`statement and no`field()\`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **A custom SQL column receives a typed dict in its JSON form**                           | A custom column type, such as a `TypeDecorator`, on a `dict[str, T]` field receives times, dates, `Decimal`, `bytes`, `uuid.UUID` and Enum values in their JSON form. One that calls a method of the Python value, such as `isoformat()`, fails on save, in `update_all()` and in `claim()`. The last two also pass a list in its JSON form.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Remove the custom column type, or make it take the [JSON forms](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A set field refuses a converted item that JSON cannot hold**                           | `update_all()` and a save raise `IncorrectUsageError` when the [`serializer`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#serializer) of a set's item type returns a value that does not fit its return annotation. An example is a dict with a NaN from a serializer declared `-> dict[str, Any]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Return a value that JSON can hold from the serializer, or remove the item before the call.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A database class names its model class**                                               | `databases.get()` raises `ConfigurationError` for a database class that sets no `database_model_class`, and the domain cannot use it. A class that subclasses a built-in database class inherits the attribute.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Set `database_model_class` to the model class of the adapter, such as `MemoryModel` for a class that delegates to `MemoryDatabase`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A rename on a database model needs `database_type`**                                   | A database model that declares `name = sa.Column("full_name")` or `name = "full_name"` with `database_type` unset raises `IncorrectUsageError`. The message names the model, the attribute and `database_type`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Set `database_type` to the database type the rename serves. See the [rename forms](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A string attribute on a memory or Elasticsearch model renames its field**              | On a model with `database_type="memory"` or `"elasticsearch"`, a class attribute such as `name = "full_name"` [renames the stored field](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns) `name` to `full_name`. Protean removes the attribute from the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove each string attribute that is not meant as a rename.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A string attribute on a SQLAlchemy model is refused**                                  | A model with a SQLAlchemy `database_type` that declares a class attribute such as `name = "full_name"` raises `IncorrectUsageError`. The message names the model and the `sa.Column("full_name")` form.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Remove the string attribute, or rename the column with `name = sa.Column("full_name")`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **An unknown name on a database model of an entity raises at `domain.init()`**           | A database model of an entity that declares a name the entity does not have [can pass registration](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#unknown-names). The next `domain.init()` or `domain.check()` then raises `IncorrectUsageError`. In 0.18, a model whose `part_of` is a class raised it at registration.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Correct the name, or remove the attribute. In a test that expects the error from `domain.register()`, call `domain.init()` inside the `pytest.raises` block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A renamed SQL column takes NOT NULL and UNIQUE from its field**                        | On a SQLAlchemy model, `name = sa.Column("full_name", sa.String(50))` [takes NOT NULL and UNIQUE](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns) from the field `name`, unless the column states `nullable` or `unique`. In 0.18, the column accepted NULL and duplicates. An existing table keeps its constraints until you migrate it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | To keep the 0.18 column, declare `name = sa.Column("full_name", sa.String(50), nullable=True, unique=False)`. To take the constraints, first fill the NULL values and remove the duplicates in the column. Then, on a database under schema migrations, run `protean db migrate`, review the migration it generates, and run `protean db upgrade`. On any other database, add the constraints with your own SQL.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`exclude` and `~Q` keep records with an unset field**                                  | `exclude(...).delete()` and `exclude(...).update(...)` also change records whose field is unset on the memory adapter and the SQL databases. Queries with `exclude()` or `~Q` return those records too. `exclude(country__in=["US", None])` returned nothing on a SQL database, and now returns every record outside the US. On PostgreSQL, `exclude(tags__any="x")` also returns a row whose list holds `None` and no `"x"`, such as `["a", None]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Add `.filter(country__isnull=False)` to the query to reach only records with a value. On a `dict` or list field, `isnull=False` also keeps a row that [stores `None` as JSON `null`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#none-in-a-json-list), and it keeps a list that holds a `None` item. For such a field, read the records, choose the ones to change in Python, and pass their identifiers to `.filter(id__in=[...])` before `update()` or `delete()`. [Negated conditions](https://docs.proteanhq.com/dev/reference/api/queryset/#negated-conditions) states the rule.                                                                                                                                                                                                                                                                                                                                                                             |
| **Two databases that generate one class name log a warning**                             | `domain.init()` logs a warning that names both databases when two managed databases, such as `my_db` and `MyDb`, give the same name to their generated outbox or `ProcessedMessage` classes. In 0.18, it logged a "Replacing Element" warning that named only the generated class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Rename one of the databases in the configuration, and use the new name in each `database` option that refers to it. The [logging reference](https://docs.proteanhq.com/dev/reference/logging/#proteandomaininfrastructure) gives the cause of the warning.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

### IR and schemas

| What changed                                                                              | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Generated `.proto` files import each other**                                            | `protoc` fails on a generated file when it cannot find the files that file imports. `protean schema generate --format protobuf` writes each registered value object and entity to a file of its own, and generated code no longer holds a copy of the type in each file. The command fails when two elements map to one file.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Pass `-I <output>/schemas` to `protoc`. Point generated code that used a copied type at the type's own full name, such as `shared.kernel.Money`. Rename one of two classes that clash. See [`protean schema generate`](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-generate) for the types that a file still nests.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Generated JSON Schema and Avro files refer to each other**                              | A validator or parser that loads one generated file alone fails. `protean schema generate --format json` and `--format avro` write a `$ref` or a full record name for each value object and entity that has its own file.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Give the JSON Schema validator every file of the tree. Parse referenced Avro files first, such as with fastavro's `load_schema_ordered()`. See [References between written files](https://docs.proteanhq.com/dev/reference/cli/schema/#references-between-written-files) for the types that a file still defines.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **The standalone `.proto` generators are deprecated**                                     | `generate_proto_schemas()`, and `generate_proto_schema()` without `import_path`, emit `RemovedInProtean021Warning`. Both raise `ValueError` when two copied classes share a name or a copied class has the element's name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Write the files with `write_schemas(domain.to_ir(), output_dir, fmt="protobuf")` or `protean schema generate --format protobuf`. Rename one of two classes that share a name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **The `min_versions_before_removal` setting is deprecated**                               | Loading a `.protean/config.toml` that sets `min_versions_before_removal` under `[compatibility.deprecation]` emits `RemovedInProtean021Warning`. The setting never had an effect. `CompatConfig(min_versions_before_removal=...)` raises `TypeError`, and reading the attribute raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Delete the key from `.protean/config.toml` and the argument from `CompatConfig()` calls. Set `removal` in `deprecated={...}` to the version in which the removal is due ([Deprecation lifecycle](https://docs.proteanhq.com/dev/reference/compatibility/#deprecation-lifecycle)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **Avro schemas no longer mark identifier fields as `uuid`**                               | A schema registry sees a changed type for each identifier that holds text, and Avro readers get a string. The generated Avro type is a plain `string` with no `uuid` logical type.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Re-register the schemas after you check the subject's compatibility mode. Parse the string into a UUID where code needs one. See [Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Deprecation versions must be strings**                                                  | `deprecated=` on an element, a field or a `FieldSpec` raises `ConfigurationError` when `since` or `removal` is a number. `diff_ir()` raises it on a malformed `deprecated` block in either IR, and `protean ir diff` exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Quote every `since` and `removal` version, such as `"0.20"`. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). See [Deprecation lifecycle](https://docs.proteanhq.com/dev/reference/compatibility/#deprecation-lifecycle).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **The IR's `$schema` URL moved**                                                          | New IR files name `https://docs.proteanhq.com/assets/ir/v{X}/schema.json` as `$schema`, and each IR schema file has the same URL as its `$id`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | None. If a tool of yours matches the `$schema` value, make it accept both URLs. `protean ir check` and `protean ir diff` [ignore the key](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-show).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **The CLI envelope and scaffold schemas name their published URL**                        | The CLI result envelope schema's `$id` is `https://docs.proteanhq.com/assets/cli/v0.1.0/envelope.schema.json`, and the scaffold ChangePlan schema's is `https://docs.proteanhq.com/assets/scaffold/v0.1.0/schema.json`. `--json` output does not change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Use the new URL where a tool loads either schema by its `$id` or keeps it in a schema registry under that `$id`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **New in `ir diff`: value type changes on `dict` and `list` fields**                      | `ir diff` reports adding, changing or removing the value type of a `dict`, `list` or `set` field as a breaking `field_type_changed`. For a union, it compares every type, so \`dict\[str, int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | str\]`changed to`dict[str, int]`breaks. Against a 0.18 baseline, an unchanged union also reports`field_type_changed`, because 0.18 did not record the types of a union. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat\` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **New in `ir diff`: stored name and `None` changes are breaking**                         | When both IRs are v0.5.0 or later, `ir diff` reports a changed stored name as a breaking `stored_name_changed`. It then also compares the attributes when a single value object field of a saved element gets another value object class. It reports a lost attribute as a breaking `field_removed`, an added required attribute with no default as a breaking `required_field_added`, and an attribute of another type as a breaking `field_type_changed`. When the newer IR is v0.5.0 or later, it reports a field that stops accepting `None` as a breaking `field_made_non_nullable` and, on a published event, `contract_field_made_non_nullable`. An older left IR gives these two only for a field whose entry shows that it accepted `None`. 0.18 rated a rename with `renamed_from` as a safe `field_renamed`. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Give the renamed field its old stored name in every [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) of the element, or rename the column in a database migration. Fill stored `None` values before you deploy a field that refuses them. See [Stored names](https://docs.proteanhq.com/dev/reference/compatibility/#stored-names), [Fields that accept `None`](https://docs.proteanhq.com/dev/reference/compatibility/#fields-that-accept-none) and [Comparing with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **New in `ir diff`: stricter field checks and changed invariants are breaking**           | `ir diff` reports a breaking `field_check_tightened` or `field_validator_changed` on an aggregate, an entity, a value object or an event. It reports a breaking `invariant_added` or `invariant_changed` on an aggregate, an entity or a value object, and a `contract_field_check_tightened` for a published event. 0.18 did not rate these changes. Against an older baseline, an option that the baseline does not record counts as added. The exception is the `max_length` of 36 on an identifier that holds generated UUID text and that the baseline records with the type `Auto`, such as the `id` that Protean adds. An unchanged `Identifier(identifier=True)` field that holds such text still reports the added `max_length`. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Correct the stored data that breaks a new rule before you deploy it. For an event, bump `__version__` and register an upcaster. See [Field checks, validators and invariants](https://docs.proteanhq.com/dev/reference/compatibility/#field-checks-validators-and-invariants) and [Comparing with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **New in `ir diff`: moving an event's Protobuf field numbers is breaking**                | `ir diff` reports a breaking `field_number_changed` when an event keeps its `__version__` and a kept field gets a different Protobuf number. A gate on `protean ir diff` or the `protean-check-compat` hook fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Bump the event's `__version__` and register an upcaster for the old version, which may return the payload unchanged ([Breaking change rules](https://docs.proteanhq.com/dev/reference/compatibility/#breaking-change-rules)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **The IR schema is now v0.4.0, and schemas type a `dict` of value objects**               | `protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails. `protean schema generate` types a `dict` of value objects as a map of that value object. In Protobuf, a value object whose name ends in `Entry` can be written under another name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones. See [Nested structures](https://docs.proteanhq.com/dev/reference/cli/schema/#nested-structures) and [Protobuf names that end in `Entry`](https://docs.proteanhq.com/dev/reference/cli/schema/#protobuf-names-that-end-in-entry).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **The IR schema is now v0.5.0, and a field's kind follows what it holds**                 | `protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails. Field entries change `kind` and `type` by the [kind and type table](#ir-field-entries-before-and-after). A field that accepts `None` carries `"nullable": true`. `invariants.pre` and `invariants.post` hold `{"name", "hash"}` entries in place of method names. A field annotated with an `Enum` carries `choices` and `enum_type`. A `has_many` field carries its declared `min_length` and `max_length`. A generated UUID text identifier that declares no `max_length` carries `max_length` 36. A value object held by a list or set on a command, an event or a value object joins a cluster. Against an older baseline, `protean ir diff` can report a breaking `field_type_changed`, `field_check_tightened` or `element_removed` for unchanged code. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails. `protean check` can report new `UNBOUNDED_INDEXED_STRING` warnings for an indexed `bytes` field or an indexed field annotated with an `Enum` of `str` values, each with no `max_length`. Generated schemas change for integer identifiers, generated UUID text identifiers, and `uuid.UUID`, `bytes`, set and typed `dict` fields. On a domain whose `identity_type` is `integer`, 0.18 wrote the added `id` as a string, and the JSON Schema rejected the payload. | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Update each tool that reads `kind` or `type` from the IR by the [kind and type table](#ir-field-entries-before-and-after). Update each tool that reads invariant names to read `name` from each entry. Review each break that `protean ir diff` reports against the [kind and type table](#ir-field-entries-before-and-after) and [Comparing with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir). Take each newly flagged field out of the index, or declare a sized column for it in a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) ([`UNBOUNDED_INDEXED_STRING`](https://docs.proteanhq.com/dev/reference/fitness-functions/#unbounded-indexed-string)). Register the new generated schemas with every registry and consumer that holds the old ones, including the schema of each element with an integer identifier. For Avro or Protobuf with an integer identifier, use an identity function that returns integers of at most 64 bits ([Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types)). |
| **Generated schemas accept `None` for a required field that accepts it**                  | `protean schema generate` gives a required field that accepts `None` a `null` branch in JSON Schema and Avro. In Protobuf, the field gets the `optional` label, unless it is a list, set or `dict`. An Avro reader that resolves new data to the old schema fails on each record where the field holds `None`. A field that refuses `None` and is not required, such as `count: int = 0`, loses the `null` branch and label that 0.18 gave it. So the new schemas refuse `null` there, and a reader on the new Avro schema fails on old data that holds it. Avro defaults change too, because 0.18 wrote `null` in place of a static default such as `0`. Against an older baseline, `protean ir diff` can give an unchanged field the Avro verdict `FORWARD` or a breaking `field_made_non_nullable`. From an element of an older IR, `generate_element_schema`, `generate_avro_schema` and `generate_proto_schema` give an optional field no `null` branch.                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)) before you run `protean schema generate --ir`, because an IR file from 0.18 does not record which fields accept `None`. If you pass an element from an older IR to one of the three single-element functions, take the element from the regenerated IR, or pass the whole IR to `generate_schemas`, `generate_avro_schemas` or `write_schemas`. Update each consumer to the new schema before a producer writes with it. Register the new generated schemas with every registry and consumer that holds the old ones. See [Optional fields](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields) for the types and defaults, and [`protean ir diff`](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-diff) for the Avro verdicts.                                                                                                                                                                                                                                                                                                                                                                              |
| **Avro schemas type the values of a `dict` of scalars**                                   | The Avro schema of a typed `dict` of scalar values changes from a map of `string` to a map of the value's type, such as `long` for `dict[str, int]`. An Avro reader of a `dict[str, date]` gets a date in place of a string.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Check the subject's compatibility mode first, because the new schema cannot read `date` values written with the old one. Register the new generated schemas with every registry and consumer that holds the old ones. See [Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **JSON Schema types the values of a `dict` of scalars**                                   | A consumer that validates with the new schema rejects a value of another JSON type in a typed `dict` of scalar values, such as `"x"` or `"1"` in a `dict[str, int]`. The 0.18 schema accepted a value of any type. When a list or set field from a Pydantic model outside Protean holds a union, the new item schema accepts each type of the union. For `Union[int, str]`, 0.18 wrote a list with no item type, and wrote a set as a `string`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Register the new generated schemas with every registry and consumer that holds the old ones. See [Nested structures](https://docs.proteanhq.com/dev/reference/cli/schema/#nested-structures) and [Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Avro schemas write a `datetime` as a `string`**                                         | The Avro type of a `datetime` field and a `list[datetime]` item changes from a `timestamp-millis` `long` to a `string`, and an Avro reader gets an ISO 8601 string. The 0.18 schema refused a `to_dict()` payload that held a `datetime` value in one of those fields.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Check the subject's compatibility mode first, because neither schema reads `datetime` values written with the other. Register the new generated schemas with every registry and consumer that holds the old ones. Parse the string where a consumer needs a `datetime`. See [Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Protobuf schemas write a `date` as a `string`**                                         | The Protobuf type of a `date` field and a `list[date]` item changes from `google.protobuf.Timestamp` to `string`, and a reader gets an ISO 8601 string. A JSON payload with a date such as `2026-01-01` did not parse against the 0.18 schema. A `dict[str, datetime]` changes from `map<string, string>` to a map of Timestamp.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Register the new generated schemas with every registry and consumer that holds the old ones. If you exchange binary Protobuf data, update producers and consumers together, because the two types have different binary encodings. Read stored binary data with the old schema and write it again with the new one. Under the new schema, a stored `date` raises a decode error, except that 1970-01-01 reads as an empty string. Parse the string where a consumer needs a `date`. See [Scalar types](https://docs.proteanhq.com/dev/reference/cli/schema/#scalar-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **The IR records each field validator, and a validator it cannot record raises**          | `domain.to_ir()` raises `IncorrectUsageError` for a validator whose arguments it cannot record. The message names the validator, the field and the argument. For a `functools.partial` whose arguments do not fit its function, it gives Python's error in place of the argument. The `protean ir` commands print the error and exit with a non-zero code, and `protean check` reports the failed IR build as an error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Store each `__init__` argument as an attribute of the same name, such as `self.limit = limit`. Replace `*args` in `__init__` with named arguments. Pass the validator a value of a type a field annotation accepts in place of a callable. See [Validator Entries](https://docs.proteanhq.com/dev/reference/ir-specification/#validator-entries) for each case that raises.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **The IR records a value object on a command or event**                                   | Against an old baseline, `protean ir diff` reports a field of a command or event that holds a value object as a breaking type change from `String`. Under `strictness = "strict"`, it exits 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A fact event's schemas list the fields of each child entity**                           | `protean schema generate` lists the fields of each child entity in the schemas of a fact event. In 0.18, those definitions were empty, such as `message ItemValueObject { }`. The Avro field of a child list is now an `array` with no default. In 0.18, its type was a union of `null` and the `array`. The committed `.protean/ir.json` is out of date, because each such field gains a `fields` map. Generation raises `ValueError` when one schema would define two of these value objects with one fully qualified name and different fields.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones. Rename one of two entities that share a class name. See [Nested structures](https://docs.proteanhq.com/dev/reference/cli/schema/#nested-structures) and [Value objects built from an entity](https://docs.proteanhq.com/dev/reference/compatibility/#value-objects-built-from-an-entity).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Value objects held by a `dict` on a message or by another value object join a cluster** | `protean ir diff` reports a breaking `field_type_changed` for a value object's own field that holds one value object, and a breaking `element_removed` for a value object that declares `part_of` and that another aggregate's field holds. Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails. `write_schemas` moves that value object's files to the `part_of` aggregate's folder, and Protobuf files import the new path.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Register the new generated schemas with every registry and consumer that holds the old ones. Rename one of two same-named value objects that land in one cluster, because `write_schemas` raises `ValueError: Several elements map to the same schema file` for them. See [Value Objects Across Aggregates](https://docs.proteanhq.com/dev/reference/ir-specification/#value-objects-across-aggregates).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Value objects outside every cluster get an IR section and schema files**                | The committed `.protean/ir.json` is stale, because the IR gains a top-level `value_objects` section. The Protobuf full name of each such value object changes from `<holder-package>.<Holder>.<Name>` to `<vo-package>.<Name>`. `protean check` reports `DEPRECATED_ELEMENT` for one marked deprecated. Two with one class name make `protean schema generate` fail with `ValueError: Several elements map to the same schema file`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Run `protean schema generate` and register the new schemas with every registry and consumer that holds the old ones. Rename one of two such value objects that share a class name. See [Unplaced Value Objects](https://docs.proteanhq.com/dev/reference/ir-specification/#unplaced-value-objects).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **JSON Schema `$defs` keys are fully qualified names**                                    | Code that looks up a `$defs` entry by class name in the JSON Schema from `protean schema show` or `generate_schemas()` does not find it. Each key is a fully qualified name, such as `billing.Address`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Look up `$defs` entries by fully qualified name ([Nested structures](https://docs.proteanhq.com/dev/reference/cli/schema/#nested-structures)). Regenerate committed schemas with `protean schema generate` and register them with every registry that holds the old ones.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **JSON Schema accepts `null` in a collection that accepts `None`**                        | The new JSON Schema accepts `null` for an item or value of a collection such as \`list\[str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | None\]`, and rejects one of another JSON type, such as a number. For such a list or `dict`, 0.18 raised `AttributeError`on Python 3.11 to 3.13 when the annotation used`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Avro gives a nullable item a `null` branch, and Protobuf refuses it**                   | The Avro schema of a collection such as \`list\[str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | None\]`accepts a`None`item, which no 0.18 Avro schema did.`protean schema generate --format protobuf`and`--format all`raise`ValueError\` for such a field, and the message names the element and the field.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **The IR lists shared field types once**                                                  | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declared by annotation uses a name from a `type` statement, such as `type OrderId = str`. Such a field names `OrderId` in `shared_type` or `content_shared_type`, and its entry no longer carries the `type`, `target` or options that `OrderId` supplies in `shared_type`. `domain.to_ir()` raises `IncorrectUsageError` when two `type` statements with one module and name differ, or when a quoted type inside a shared type names different types in two elements.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). In each tool that reads field entries from the IR, except a custom lint rule, call `resolve_shared_types()` from `protean.ir.shared_types` first ([Resolving a field](https://docs.proteanhq.com/dev/reference/ir-specification/#resolving-a-field)). A custom lint rule receives an IR that Protean has already resolved. Rename one of two `type` statements that share a module and name. Write a quoted type inside a shared type without quotes when it names different types. See [Shared Types](https://docs.proteanhq.com/dev/reference/ir-specification/#shared-types).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **The IR keeps the type of list choices**                                                 | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declares its choices as a list of values that are not all strings.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). See `choices` under [Field Attributes](https://docs.proteanhq.com/dev/reference/ir-specification/#field-attributes).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **The IR follows a handler's helpers for `invokes` edges**                                | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a handler calls an aggregate method through a module-level function or a private method called on `self`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). See [Method Edges](https://docs.proteanhq.com/dev/reference/ir-specification/#method-edges).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **The IR records the stored names of a database model**                                   | `protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when the domain has a database model, or a child entity whose parent link Protean adds. The IR gains the keys `element`, `stored_names` and `links`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). See [Other Cluster Elements](https://docs.proteanhq.com/dev/reference/ir-specification/#other-cluster-elements), [Projections & Read Side](https://docs.proteanhq.com/dev/reference/ir-specification/#projections-read-side) for the model of a projection, and `links` under [Field Attributes](https://docs.proteanhq.com/dev/reference/ir-specification/#field-attributes).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **The IR keeps a Pydantic `gt` or `lt` bound exclusive**                                  | The IR writes a Pydantic `gt` bound as `greater_than` and an `lt` bound as `less_than`, and the generated JSON Schema changes with it. `ResolvedField.min_value` and `max_value` stay `None` for them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Generate the schemas again. Read `ResolvedField.greater_than` or `less_than` for these bounds. Write `field(greater_than=0)` in place of `Annotated[int, Field(gt=0)]` ([Exclusive bounds](https://docs.proteanhq.com/dev/reference/fields/arguments/#greater_than-and-less_than)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A version with a text segment may not reach a `removal` version**                       | `diff_ir()` and `classify_changes()` no longer rate the removal of a deprecated field or published event as expected when the first segments that differ between `current_version` and `removal` are not both numbers. 0.18 compared two text segments as text, and rated the removal as expected for `v9.9` against `v2.3`. 0.18 did the same for `2.3.post1` and `2.3.0rc1` against `2.3`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Pass a `current_version` of numbers only, such as `"2.3"`, and write `removal` the same way. See [Deprecation grace](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Schemas accept `None` for a `Literal` or an Enum that lists it**                        | JSON Schema and Avro give a `null` branch to a field typed by a `Literal` that lists `None`, such as `Literal["a", None]`, or by an Enum with a `None` value, and to the items or values of a list, set or `dict` of either. `protean schema generate --format protobuf` and `--format all` raise `ValueError` for such a list, set or `dict`. 0.18 wrote a field as a string when its type was a `Literal` with `None` first or an Enum with a `None` value. When the other values have one type, all three formats now write that type: an integer for `Literal[None, 3]`, and a float for `Literal[None, 1.5]`. In Avro, the items of a list and the values of a `dict` change from `string` to `["null", <type>]`, such as `["null", "long"]` for integers. 0.18 wrote a set of either as a string, and JSON Schema and Avro now write an array. Against a 0.18 baseline, `protean ir diff` reports a breaking `field_type_changed` for each field whose type changed and for each such list, set or `dict`.                                                                                                                                                                                                                                                                                                                                                                                                                | Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). Update each consumer that reads a changed field, item or value as a string to read its new type or `null`. Register the new generated schemas with every registry and consumer that holds the old ones. To generate Protobuf schemas, remove `None` from the item or value type. See [Optional fields](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

### CLI

| What changed                                                                       | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ---------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **`ir diff` exits 3 for non-breaking changes and 2 for errors**                    | `protean ir diff` exits 3 for non-breaking changes only, and 2 for a usage, load or config error, with the message on stderr. Under `strictness = "off"`, an IR that does not load exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Accept 3 as the code for safe changes in a CI gate. Treat 2 as a failed gate that needs fixing. See [`protean ir diff`](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-diff).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **`upgrade --check` exits 1 for warnings and 2 for errors**                        | `protean upgrade --check` exits 1 for warning findings and 2 for a usage or environment error. Error messages go to stderr, and stdout stays empty under `--format json`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Read 1 as warnings found and 2 as a run that failed. Check the exit code to detect an error in place of parsing stdout as JSON. See [Exit codes](https://docs.proteanhq.com/dev/reference/cli/upgrade/#exit-codes).                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **`check` exits 2 when the domain module raises at import**                        | When the domain module raises an error other than `ImportError` at import, `protean check` prints the error and exits 2. The other commands that print the result envelope under `--json` print the error envelope and exit 2, except `protean verify`, which exits 3.                                                                                                                                                                                                                                                                                                                                                                                                       | Read exit code 2 from `protean check` as a domain that did not load. See [the exit-code convention](https://docs.proteanhq.com/dev/reference/cli/conventions/#the-exit-code-convention).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A domain module's output during a CLI load goes to stderr**                      | Output that a domain module or a custom lint rule writes to stdout goes to stderr while a CLI command, such as `protean check` or `protean ir show`, or an MCP tool loads the domain. `protean server`, `protean shell` and `protean observatory` leave it on stdout.                                                                                                                                                                                                                                                                                                                                                                                                        | Read a domain module's printed output from stderr, for example with `2>&1` or `2>domain.log`. See [Clean stdout](https://docs.proteanhq.com/dev/reference/cli/conventions/#clean-stdout).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A domain or IR load error goes to stderr**                                       | When the domain or `--ir` file fails to load, `protean ir show`, `schema show`, `schema generate`, `schema render` and `docs generate` write the error to stderr and leave stdout empty. The exit code stays 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Read the error from stderr, for example with `2>&1`. Capture stderr to keep a record, because `--log-config` handlers no longer receive the error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`protean dlq replay` exits 1 when the replay fails**                             | `protean dlq replay` exits 1 when it prints "Failed to replay message". In 0.18 it exited 0.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | In a script, treat exit code 1 as a failed command and check the output for the reason. See [Error handling](https://docs.proteanhq.com/dev/reference/cli/data/dlq/#error-handling).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **`protean db drop` drops the tables of a SQL database**                           | `protean db drop` deletes the domain's tables and their rows. In 0.18 it left every table in place and still reported success. `domain.drop_database()` left them too when nothing had used them earlier in the process.                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Remove `protean db drop` from a script that has to keep its data. `protean db setup` alone creates the missing tables. See [what the command drops](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-drop).                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`protean new` drops the `migrate` target and lists empty folders**               | A project that `protean new` generates has no `migrate` Makefile target, so `make migrate` stops with "No rule to make target". The `--dry-run` list and the `create_project` return value include empty folders with a trailing `/`.                                                                                                                                                                                                                                                                                                                                                                                                                                        | Run `make db-migrate m="message"` and `make db-upgrade` on a SQL project ([Schema migrations](https://docs.proteanhq.com/dev/reference/cli/project/new/#schema-migrations)). Skip or handle list entries that end in `/`.                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **`protean check` reads imports inside a method**                                  | `protean check` resolves names imported inside a method, so a domain that imports inside methods can get new or fewer findings. `protean ir check` reports a materialized IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Run `protean check` and fix or suppress each new finding. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **`protean check` reports a `__post_init__` method**                               | `protean check` reports the warning `POST_INIT_NEVER_CALLED` for each concrete aggregate, entity, value object, command, event, query, projection and process manager that defines or inherits `__post_init__`. The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                             | Move each validation rule and other setup out of the method, as [the rule's page](https://docs.proteanhq.com/dev/reference/fitness-functions/#post-init-never-called) shows for each element kind, or suppress the finding. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                 |
| **`protean check` reports an Enum field compared with a raw value**                | `protean check` reports the warning `ENUM_COMPARED_WITH_RAW_VALUE` for each method comparison of an Enum field with a raw value, such as `self.status == "shipped"`. The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                                                                        | Compare the field with the member the message names, such as `self.status == OrderStatus.SHIPPED`, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#enum-compared-with-raw-value). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                              |
| **`protean check` reports a plain alias used as a field type**                     | `protean check` reports the warning `PLAIN_ALIAS_FIELD_TYPE` for each field whose type uses a [plain alias](https://docs.proteanhq.com/dev/reference/fitness-functions/#plain-alias-field-type) such as `CustomerId = str`. The alias must name simple types or collections of them, and a module in the domain's folder must assign it. The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                    | Write the `type` statement the message names, such as `type CustomerId = str`, or suppress the finding. When the message also gives a new declaration for the field, write both lines. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`protean check` reports a value object that does not match its entity**          | `protean check` reports the warning `VALUE_OBJECT_ENTITY_MISMATCH` for each entity field that a value object passed to `from_value_object()` lacks or declares with a different type or limit. It skips the link to the parent and each `auto()`, `timestamp()` and `@computed` field of the entity. The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                        | Declare the field on the value object with the entity's type and limits, or suppress the finding. See [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#value-object-entity-mismatch). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                        |
| **`protean check` reports cycles through shared identity types**                   | `protean check` reports the warning `CIRCULAR_CLUSTER_DEPENDENCY` when aggregates link to each other through shared identity types, such as `order_id: OrderId`. In 0.18 it followed only `Reference` fields. The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                                                                                                                               | Replace one direction of the cycle with a domain event or a process manager, or suppress the finding. [Fitness functions](https://docs.proteanhq.com/dev/reference/fitness-functions/#circular-cluster-dependency) lists the fields that add a link. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                        |
| **`HANDLER_PERSISTS_AND_CALLS_OUT` follows each run of a method**                  | `protean check` follows the runs of a method, where it compared source positions before. It reports a loop that calls out, persists and can start another iteration, and an external call that runs after a `repository_for(...)` call in the same expression. It no longer reports a persist and an external call on separate runs. When a domain's findings change, `protean ir check` reports the IR as stale.                                                                                                                                                                                                                                                            | Split each newly reported method, or suppress the finding. See [the runs that the rule follows](https://docs.proteanhq.com/dev/reference/fitness-functions/#handler-persists-and-calls-out). Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`protean check` no longer reports `VALUE_OBJECT_MUTABLE_FIELD`**                 | `protean check` reports no finding for a list, dict or set field on a value object, because [these fields refuse in-place changes](#list-dict-and-set-values-of-value-objects-and-messages-refuse-in-place-changes). A run whose only findings were this warning exits `0`. `DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                             | Remove code that reads `DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD`. Keep or delete a `suppress_checks` or `[lint.suppressions]` entry that names the code. The domain initializes with or without the entry.                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`protean new` and `protean add` write the class form**                           | New slices use base classes, class keywords and an `identity.py` with the aggregate's identity type. The aggregate has an identifier such as `example_id` and no `id`. `generate_slice_plan()` called with three positional arguments, or with no `project_root`, raises `TypeError`. `emit_model()` raises `ModelEmitError` for a slice that `protean add` writes, because its identity type and `auto()` identifier have no text form. `protean add` exits `2` in a project with `identity_strategy = "function"` and `identity_type = "string"`.                                                                                                                          | Drop the `domain_var` argument from `generate_slice_plan()` calls, and pass the project's folder as `project_root=`. Remove `id` and `<slug>_id` from the aggregate in a `--from-model` file. Where `protean add` refuses the identity settings, write the slice by hand and give the identifier a `max_length`. See [what the slice generator refuses](https://docs.proteanhq.com/dev/reference/cli/project/add/#what-the-slice-generator-refuses). Rename an element that clashes with a name the generated module imports. Run `protean upgrade` on files that earlier releases wrote, because [the element decorators are removed](#the-element-decorators-are-removed). |
| **The agent skills and rules teach the class form**                                | Files that `protean dx install` or `protean new` 0.18 wrote still teach the domain decorators, and the 0.18 Claude Code plugin teaches the old field functions too. In code written from these files, an element decorator raises `AttributeError`, and an import of the `Base*` name of an element kind raises `ImportError`. See [The element decorators are removed](#the-element-decorators-are-removed). Each skill's example file `assets/<stem>.py` is now a folder `assets/<stem>/`. The `generate-test-scaffold` skill has a `tests/conftest.py` in each example folder, which imports the domain from `myapp.domain`, in place of the shared `assets/conftest.py`. | Run [`protean dx refresh`](https://docs.proteanhq.com/dev/reference/cli/project/dx/#verbs). Claude Code plugin users run `claude plugin marketplace update proteanhq`, then `claude plugin update protean@proteanhq`. Change prompts and scripts that name `assets/<stem>.py`.                                                                                                                                                                                                                                                                                                                                                                                               |
| **The teaching skills declare money as `Decimal`**                                 | The skills declare a money field as `Decimal` with `field(precision=19, scale=4)`, where most 0.18 skills used `Float`. Code that an agent adds next to a `float` amount can raise `TypeError`, because Python does not combine a `Decimal` with a `float`. A `Decimal` field at scale 4 rejects a value with more than four decimal places.                                                                                                                                                                                                                                                                                                                                 | Existing code needs no change. To move a field from `float` to `Decimal` on a relational database, write a migration that changes the column to a numeric type. Write a factor as `Decimal("0.08")`, and compare a total with `Decimal("59.98")`. See [`decimal.Decimal`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal).                                                                                                                                                                                                                                                                                                                           |
| **`protean upgrade-check` is now `protean upgrade --check`**                       | `protean upgrade-check` is removed. `protean upgrade --check <path>` lists old forms as `warning` findings and exits `1`. It runs the readiness checks only with `--domain`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Change scripts and CI jobs to `protean upgrade --check . --domain=my_app`. Pass `--domain` with `--opportunities` or `--pinned-version` too. See the [`protean upgrade` reference](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md).                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`protean upgrade` rewrites decorators and `register()` options**                 | `protean upgrade <path>` rewrites a domain decorator as a base class, and moves the options of a decorator or a `register()` call to the class statement. It deletes the `register()` calls that a domain's folder makes redundant. It lists each form that it leaves unchanged.                                                                                                                                                                                                                                                                                                                                                                                             | Read [what the rewrite changes](https://docs.proteanhq.com/dev/reference/cli/upgrade/#what-the-rewrite-changes). Change by hand each [form that the command leaves](https://docs.proteanhq.com/dev/reference/cli/upgrade/#forms-the-rewrite-leaves-unchanged). Restore the deleted `register()` calls of a domain when the command [does not trace](https://docs.proteanhq.com/dev/reference/cli/upgrade/#where-each-class-gets-its-domain) its `init(traverse=False)` call.                                                                                                                                                                                                 |
| **`protean upgrade` rewrites field functions**                                     | `protean upgrade <path>` rewrites a field function in a class body as an annotation, with `field()`, `auto()` or `timestamp()` where needed. `protean upgrade --check <path>` reports each one as `OLD_FIELD_FUNCTION`, `INCREMENT_REMOVED`, `IDENTIFIER_NEEDS_MAX_LENGTH` or `OLD_VALUE_OBJECT_FROM_ENTITY`. A `Custom` field becomes [`field(converter=..., serializer=...)`](#custom-becomes-fieldconverter-serializer).                                                                                                                                                                                                                                                  | Change by hand each [field call that the command leaves](https://docs.proteanhq.com/dev/reference/cli/upgrade/#field-declarations). Review the [behaviour findings](https://docs.proteanhq.com/dev/reference/cli/upgrade/#output) after a rewrite. Replace each use of a removed [`Reference` attribute](https://docs.proteanhq.com/dev/reference/cli/upgrade/#references-to-another-aggregate) with the new field. Add `field(max_length=...)` to keep a length limit. The stored column keeps its 255-character bound until a migration widens it.                                                                                                                         |
| **`protean upgrade` moves stored names to database models**                        | `protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function from an element to its database models. `protean upgrade --check <path>` reports `OLD_REFERENCED_AS`, `OLD_ELEMENT_SCHEMA_NAME` and `OLD_ELEMENT_RAW_INDEX` for them.                                                                                                                                                                                                                                                                                                                                                                                        | [Check the result](#check-the-result) after a rewrite.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **`protean upgrade` rewrites child methods and value objects made from an entity** | `protean upgrade <path>` rewrites calls of `add_<field>`, `remove_<field>`, `get_one_from_<field>` and `filter_<field>` as list code, and writes the class that `ValueObjectFromEntity` or `value_object_from_entity()` built. `--check` reports these uses as `OLD_CHILD_METHOD` and `OLD_VALUE_OBJECT_FROM_ENTITY`. After the rewrite, removing an absent child raises `ValueError`, a lookup returns the first of several matches, and a written class raises `ValidationError` for a value outside the entity's limits.                                                                                                                                                  | Review the [behaviour findings](https://docs.proteanhq.com/dev/reference/cli/upgrade/#output) after a rewrite. Change by hand each [child method call](https://docs.proteanhq.com/dev/reference/cli/upgrade/#child-method-calls-left-unchanged) and each [value object use](https://docs.proteanhq.com/dev/reference/cli/upgrade/#value-objects-made-from-an-entity-left-unchanged) that the command leaves.                                                                                                                                                                                                                                                                 |
| **`protean new --from-model` drops the `text` and `identifier` types**             | A model file that declares a field as `text` or `identifier` makes `protean new --from-model` fail with an error that names the replacement. In `protean.scaffold`, `emit_model` raises `ModelEmitError` on an IR field of kind `text` or `identifier`, and `generate_slice_plan` raises `SliceGeneratorError` on a field of type `Text` or `Identifier`.                                                                                                                                                                                                                                                                                                                    | Write `string` in place of `text` and `identifier`. Write `string(key)` for the key field of a projection ([Building from a model](https://docs.proteanhq.com/dev/reference/cli/project/new/#building-from-a-model)).                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **`ir show` and `ir check` find the domain without `--domain`**                    | Without `--domain` and with `PROTEAN_DOMAIN` unset, `protean ir show` and `protean ir check` look for the domain from the current folder, as `protean check` does. In 0.18 they exited 2 with a missing-option error.                                                                                                                                                                                                                                                                                                                                                                                                                                                        | A script that passes `--domain` needs no change. When `PROTEAN_DOMAIN` is set, both commands load the domain it names and ignore `--domain`, as in 0.18. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the search order.                                                                                                                                                                                                                                                                                                                                                                                               |
| **`protean check` no longer reports `CROSS_AGGREGATE_REFERENCE`**                  | `protean check` reports no finding with this code, because a field annotation that names another aggregate raises `IncorrectUsageError`. A suppression that names the code has no effect.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Delete the code from `suppress_checks` and `[lint.suppressions]`. Hold the other aggregate's identifier in the field, such as `customer_id: str`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`protean eventstore dlq replay` records a command's idempotency key**            | When the replay of a command handler succeeds, the command's idempotency key is recorded as `success`. Until the entry's TTL ends, `domain.process()` treats a repeat of the key as a duplicate, and the command handler's subscription skips the command when it reads it again. In 0.18 a replay left the key's entry unchanged.                                                                                                                                                                                                                                                                                                                                           | Give a command a new idempotency key to submit it again after a successful replay. See [`protean eventstore dlq replay`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/#protean-eventstore-dlq-replay).                                                                                                                                                                                                                                                                                                                                                                                                                                                   |

### Domain model

| What changed                                                                                     | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Email port removed**                                                                           | `@domain.email`, `Domain.send_email()`, `BaseEmail`, the email providers and the `sendgrid` extra are gone, and code that uses them raises `AttributeError` or `ImportError`. Protean ignores an `[email_providers]` block.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Send email from an event handler or subscriber that calls your own notification service. Delete `[email_providers]` blocks, including those in environment sections.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **APIs deprecated for removal in 0.19.0 are removed**                                            | Code that uses an API 0.18 scheduled for removal in 0.19.0 raises `ConfigurationError`, `ImportError`, `AttributeError` or `TypeError`. These are `is_event_sourced=`, `published` on a command, `Method`, `Nested`, `pickled=` on `List` and `protean.utils.*` shims.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Use `event_sourced=` in place of `is_event_sourced=`. Remove `published` on commands, `Method`, `Nested`, `pickled=` on `List` and the `protean.utils.*` shim imports.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **State-based aggregates save their events only through `add()`**                                | Events raised on a state-based aggregate that was only read are not saved at commit, with no log and no error. Events raised on an aggregate before its removal with `_dao.delete()` are not saved either. Tests that expect such an event in the event store or the outbox fail.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Call `repository.add()` on the aggregate after its last change, and again after any later change.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A cache refuses a projection whose identifier is `None`**                                      | `Cache.add()` and `Cache.remove()` raise `IncorrectUsageError` for a projection whose identifier is `None`. In 0.18, a projection declared `Auto(identifier=True, default=None)` could hold `None`, and every such projection of one class shared one cache entry.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Pass the identifier when you create the projection. Or declare the identifier as `pid: str = auto(identifier=True)`, so that Protean generates it. See [`Projection`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A cache-backed projection rejects a database model**                                           | A database model for a cache-backed projection raises `IncorrectUsageError`. Registration raises when the model names the projection as a class and the projection already has its cache. `domain.init()` raises in every other case.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Delete the model. To keep its table name or columns, store the projection in a database instead of a cache. See [`Projection`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **An event-sourced aggregate cannot declare a unique field**                                     | A `unique=True` field on an event-sourced aggregate or one of its entities raises `IncorrectUsageError`, when the aggregate registers or at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Remove `unique=True` from the field. The [`unique` reference](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) gives the reason and exempts the identifier.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **An event-sourced aggregate cannot declare a unique index**                                     | An `Index(..., unique=True)` on an event-sourced aggregate or one of its entities makes `domain.init()` raise `IncorrectUsageError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Remove `unique=True` from the index. A non-unique `Index` still passes. See [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#validation).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Two query handlers for one query raise at `domain.init()`**                                    | Two query-handler classes that read one query make `domain.init()` raise `IncorrectUsageError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Keep one handler per query. Merge the logic into one `@read` method on one handler class, or delete the handler you do not need. See [`QueryHandler`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#query-handler).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **A retried `domain.init()` raises the first error again**                                       | A second call to `domain.init()` after a failed one raises the same error as the first. `init()` rebuilds the handler maps of every command handler, projector, query handler and process manager.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Fix the handler that the error names, then call `init()` again.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **An unused `identity_function` raises at `domain.init()`**                                      | A domain with an `identity_function` and the default `identity_strategy`, `uuid`, makes `domain.init()` raise `ConfigurationError`. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Remove `identity_function` from `Domain(...)` to keep UUIDs. To use the function, set `identity_strategy = "function"` in `domain.toml`. On the `string` identity type, then declare `id: str = field(identifier=True, max_length=N, default_factory=...)` on each element that relies on the added `id`, as in [A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length). The [`identity_function` reference](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#identity_function) names the elements that raise.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A configuration section that is not a table raises `ConfigurationError`**                      | Loading the domain's configuration raises `ConfigurationError` when `tool` or `tool.protean` in `pyproject.toml`, or the section that `PROTEAN_ENV` names, holds a value that is not a table. The message names the section. A setting whose default is not a table, such as `testing` or `debug`, is an exception: with `testing = true` and `PROTEAN_ENV=testing`, the configuration loads and no overlay applies.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Write the section as a table, such as `[tool.protean]`, or point `PROTEAN_ENV` at a section that is a table.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A string reference that names two registered elements raises the ambiguous code**              | A string reference such as `part_of="Order"` that matches two registered elements of one kind, such as two aggregates, makes `domain.init()` raise `ConfigurationError` with code `CONFIG_AMBIGUOUS_ELEMENT_NAME`. An entity's `part_of` and a child entity field raise it also when one element is an aggregate and the other is an entity. `protean check` reports the same error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | In a class keyword, name the class by its fully qualified name, as in `part_of="shop.billing.Order"`. In a field annotation, import the class and name it without quotes. You can also rename one class. Check `exc.code` where code matched the `Unresolved references` text. See [`CONFIG_AMBIGUOUS_ELEMENT_NAME`](https://docs.proteanhq.com/dev/reference/init-diagnostics/#config-ambiguous-element-name).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **An annotation that names an undefined class raises at `domain.init()`**                        | `domain.init()` raises `ConfigurationError` when a quoted field annotation on an aggregate, entity, event, command, query, projection or process manager names a class that does not exist.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Correct the name, or define the value object it names in the element's module or register it with the domain. See [Deferred annotations](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#deferred-annotations).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A child leaves the link to its parent to the parent's field**                                  | A child held by an annotated field, such as `comments: list[Comment]`, raises `IncorrectUsageError` when it declares a `Reference` to its parent, or another field under the parent's name. The parent's class statement raises it. When the annotation holds a name that does not resolve yet, `domain.init()` raises it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Annotate the parent's field, and delete the `Reference` from the child. To keep the name of its link, set `via` on the parent's field. Rename a field of another kind that uses the parent's name. See [Link to the parent](https://docs.proteanhq.com/dev/reference/fields/association-fields/#link-to-the-parent).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A child list field records changes to its list**                                               | Assigning a list to a `list[X]` field of child entities replaces the children, where 0.18 added to them. `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` change the stored children and run the invariants, where 0.18 saved nothing. `insert`, `sort`, `reverse`, `*=` and an assignment to an index or a slice raise `NotSupportedError`. Adding a child that the list holds, or its identity in another object, raises `IncorrectUsageError`. In a replay, code that reads a list named in `reserved` raises `AttributeError`, and `hasattr(self, "items")` is true.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | To keep the current children, call `append` or `extend` in place of the assignment. Replace `insert` and `items[i] = x` with `append`, after a `remove` where the new child takes the place of an old one. Replace `sort` and `reverse` with `sorted(order.items, key=...)` where you read the list. Change a current child in place, and do not assign a copy of it. To edit a list without changing the aggregate, copy it with `list(order.items)`. Loop over `list(order.items)` when the loop adds or removes children, because a loop over `order.items` skips children and raises no error. In an `@apply` method of an old event, delete a guard such as `getattr(self, "items", None) or []` or `hasattr(self, "items")`, and delete the code that reads the removed list. The [list operations reference](https://docs.proteanhq.com/dev/reference/fields/association-fields/#list-operations) lists each call, and the [compatibility reference](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification) describes `reserved` in a replay. |
| **A child entity's invariants run once an aggregate holds it**                                   | Building or changing an entity that has not joined an aggregate runs none of its `@invariant` methods. When it joins, a failed one raises `ValidationError` with the aggregate's class as `location` and the key the invariant raises, such as `code` in place of `badge.code` for `badge={...}`. An entity saved through its own repository can store a value that breaks an invariant, and loading the aggregate then raises `ValidationError`. An `@apply` method that appends a child to a new entity checks the rules of the entity's child field in replay too, so an old event can fail a rule tightened later.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Add the entity to its aggregate in a test that expects an invariant to raise. Move an `except ValidationError` from the entity's constructor to the call that adds the entity. Read the key the invariant raises in `messages`. Change an entity through its aggregate in place of its own repository. Keep a rule on a child's own child field wide enough for the stored events, or move the rule to an `@invariant.post` method. See [Invariants of an entity before it joins](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#invariants-before-an-entity-joins), the [checks of a child field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) and the [errors of `from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#one-error-for-the-whole-tree).                                                                                                                                                                                                                                        |
| **`from_value_object()` generates a child's identifier**                                         | `from_value_object()` generates the identifier of a nested child entity when the value object holds `None` for it and the identifier has a default, such as the added `id`. 0.18 raised `ValidationError`. It also fills the child's `timestamp()` fields that hold `None`, unless the aggregate is event-sourced.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Change a test or an `except ValidationError` that expects the error for a child with no identifier. To refuse such a child, check its identifier before you call `from_value_object()`. [Building from a value object](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_value_object) lists the values it fills.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A removed child keeps its own children**                                                       | A child removed from a child list field, or a single child field set to `None`, keeps its own child fields. A child moved to another field of its parent keeps its children in memory and in storage.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Clear a removed child's fields in your own code where you expected them empty.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A child moved to an occupied single child field replaces the child there**                     | Moving a stored child to a single child field that holds another child, such as \`badge: Badge                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | None`, stores the moved child. The save deletes the replaced child and the entities enclosed in it. In 0.18, the save deleted the moved child without an error or raised `ObjectNotFoundError\`, depending on the order of the two fields in the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A child saved under another parent stays stored**                                              | A stored child taken out of one parent and assigned to a single child field of another parent in the same aggregate stays stored when it no longer holds its link to the old parent. In 0.18, the save deleted the child without an error or raised `ObjectNotFoundError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove code that worked around the lost child or the error, such as a second save that adds the child again. Where you relied on the save to delete the child, set the new parent's field to `None` before the save. The [relationships guide](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent) lists the moves that leave the old link in place.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **A state-stored aggregate refuses a child of another aggregate**                                | Linking a child under a parent outside the aggregate object that holds the child raises `IncorrectUsageError`. A copy of an aggregate and a second load of it count as other aggregates, and a removed child still belongs to its aggregate. In 0.18, an assignment, a constructor and `add_<field>()` moved the child and left it in the old aggregate's field. `append` and `extend` changed the list in memory only, and `+=` could leave the child unsaved under the new parent.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Call `remove` on the child list of the old aggregate, or set its single child field to `None`. Then add a new child built from the values of the old one, with new nested children, and leave out the old identities. To move a child inside one aggregate, follow the steps in [Move an entity to another parent](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent). In place of a child from a second load of the aggregate, use the child of the object you change. In code that retries after a `UnitOfWork` rolls back, build a new child for each attempt. [Entities of another aggregate](https://docs.proteanhq.com/dev/reference/fields/association-fields/#entities-of-another-aggregate) lists the calls that raise.                                                                                                                                                                                                                                                                                             |
| **A new object with the stored identity replaces the stored child in a single child field**      | Assigning a new object such as `Note(id=order.note.id, text="n2")` to a single child field, directly or after `None`, stores the new object's values and deletes the entities enclosed in the stored child. The save raises `ValidationError` when an invariant fails without them. The assignment raises `ValidationError` while another single child field of the same parent holds the stored child. In 0.18, a direct assignment dropped the new values of the plain fields without an error, and one after `None` raised `ValidationError` on save.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | To keep the enclosed entities, change the fields of the stored child in place, as in `order.note.text = "n2"`. You can also assign the new object first, and then call `clear()` on its child list and `extend()` with those entities, or assign them to its single child fields. `append` with no `clear()` before it raises `IncorrectUsageError` for one of their identities. When another single child field holds the stored child, set that field to `None` before you assign the new object. See [Removed and replaced children](https://docs.proteanhq.com/dev/reference/fields/association-fields/#removed-and-replaced-children).                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A new object with a removed child's identity replaces the stored child in a child list**       | Removing a stored child from a child list field and adding a new object with its identity, such as `Line(id=line.id, name="new")`, deletes the entities enclosed in the stored child and stores the ones you gave the new object. When the new object goes into the same field of the same parent object, the save raises `ValidationError` if an invariant fails without the deleted entities. The save also discards your edits to the entities that such a new object loaded from storage. In 0.18, the save kept the enclosed entities. It dropped an entity with a stored identity that you gave the new object, or raised `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | To keep the enclosed entities and your edits to them, change the fields of the stored child in place. You can also add the new object first, and then call `clear()` on its child list and `extend()` with those entities, or assign them to its single child fields. `append` with no `clear()` before it raises `IncorrectUsageError` for one of their identities. See [Removed and replaced children](https://docs.proteanhq.com/dev/reference/fields/association-fields/#removed-and-replaced-children).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Abstract events and commands cannot be created**                                               | Creating an event or command declared with `abstract=True` raises `NotSupportedError`. Reading a stored event of a class with `abstract=True` and `part_of` raises `DeserializationError`, and an event-sourced aggregate with one in its stream fails to load.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Declare a concrete subclass that belongs to an aggregate, and create that. To keep stored events readable, remove `abstract=True` from a class that has `part_of`. See [`abstract`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#abstract).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **An inner `class Meta:` raises `ConfigurationError`**                                           | An element class that declares an inner `class Meta:` raises `ConfigurationError`. The check runs on every class statement, including a subclass of `ElasticsearchModel`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Move each option to a class keyword, as in `class Ledger(Aggregate, limit=50):`. An Elasticsearch model keeps its inner `class Index:`. See [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **`domain.init()` registers each class in the domain's folder**                                  | `domain.init()` imports the modules at every depth of the domain's folder and registers each element class in them. In 0.18, a class with no decorator and no `register()` call stayed unregistered. Two domains on one folder, unregistered classes and test folders under the domain file can raise. A base class in the folder registers as an element of its own. A class that registered only because `init()` imported a folder it skips, such as a migrations folder, no longer registers.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Give each domain its own folder, declare shared base classes with `abstract=True`, and register classes before `init()`. Add `abstract=True` by hand to each existing `<Name>Base` class that `protean add` wrote to `aggregate_base.py`. Move a module from a skipped folder into a folder that `init()` imports, or import it where the domain runs. [Skipped folders](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#skipped-folders) lists the folders that `init()` skips.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **A class belongs to one live domain at a time**                                                 | When a second domain registers a class that a live domain holds, `register()` and `init()` raise `IncorrectUsageError`. `register_external_event()` raises it when its type string differs from the one the holding domain sets.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Call `close()` on each domain when its test ends. Map an event your domain registers only under the domain's own type string. See [One live domain per class](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#one-live-domain-per-class).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **One type string names one class in a domain**                                                  | `register_external_event()` or `domain.init()` raises `IncorrectUsageError` when a domain maps an external event under a type string that already names another class. It also raises for any version of the type string of an event or command of the domain. In 0.18 the class written last took the string with no error, so a message loaded as that class and a handler of the other class received it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Map an external event under a type string whose domain and class name match no event or command of your domain. [Type strings](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#type-strings) lists the strings that clash.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **mypy with the plugin checks class keywords on Pydantic kinds**                                 | With `protean.ext.mypy_plugin` enabled, mypy reports a misspelt class keyword on an aggregate, entity, value object, command, event, query, projection or process manager as `[call-arg]`, and a value of the wrong type as `[arg-type]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Fix the keyword the error names. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#class-keywords) lists the keywords the plugin leaves unchecked.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **mypy with the plugin reports `id=` beside a declared identifier**                              | With `protean.ext.mypy_plugin` enabled, mypy reports a read of `.id` as `[attr-defined]` on an aggregate, entity or projection whose identifier has another name, such as `pid: str = auto(identifier=True)`. The class or a parent element can declare the identifier. In 0.18 the read had the type `str`. mypy also reports `id=` as `[call-arg]`. In 0.18 it did not report that argument on a class with an element decorator.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Remove the `id=` argument, which raises `ValidationError` at runtime. Read the declared identifier, such as `order.pid`, in place of `order.id`. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#known-limitations) lists the identifiers the plugin does not detect.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **pyright and mypy report a call that leaves out a required field**                              | For a class that extends a Protean base, pyright and mypy can report a constructor call that leaves out a required field, with or without `protean.ext.mypy_plugin`. They also report a call that passes a field declared with `field(init=False)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Pass the required field in the call, or give the field a default. Remove the argument for a field declared with `init=False`. The type-checking reference states [which fields each checker requires, and which keywords a subclass must pass](https://docs.proteanhq.com/dev/reference/type-checking/#constructor-keywords).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **pyright and mypy check the arguments of `field()` against the annotation**                     | pyright and mypy, with or without `protean.ext.mypy_plugin`, report a `default`, `default_factory` or `choices` value that does not match the field's annotation, such as `code: str = field(default=1)`. They also report an unknown key in the `error_messages` of `field()` and `timestamp()`, and a variable of type `dict[str, str]` passed as `error_messages` to either. pyright reports the same two errors in `auto()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Write each value in the annotated type, such as `price: Decimal = field(default=Decimal("0"))`. Annotate a field that has `default=None` with an optional type, such as \`str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **mypy with the plugin adds no `id` for `auto_add_id_field=False` or `abstract=True`**           | With `protean.ext.mypy_plugin` enabled, the `.id` of an aggregate or entity has the type `Any` when its class statement passes `auto_add_id_field=False` or `abstract=True`, and neither the class nor a parent element has an `id` or another identifier. A declared or inherited `id` keeps its type. mypy reports the read as `[attr-defined]` when the identifier has another name. In 0.18 the `.id` had the type `str` on a class that also had an element decorator.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | On such a class with `auto_add_id_field=False`, remove each read of `.id`, because the class has no `id` field at runtime. If the class has an identifier under another name, read that field. On such a class with `abstract=True`, keep a read of `self.id` in a method when each concrete subclass has an `id`. If mypy then reports `[no-any-return]`, convert the value, such as `str(self.id)` for a string identity.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A `@model_validator` on a domain class raises**                                                | An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a Pydantic `@model_validator`, in any mode, raises `IncorrectUsageError` when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | On an aggregate, an entity or a value object, state a rule across fields as an [`@invariant`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md). For any other kind, check the rule in the aggregate or the handler. Reshape input in a factory method before you construct the object. See [Pydantic validators and settings](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A `@computed_field` on a domain class raises**                                                 | An aggregate, entity, value object, command, event, query, projection or process manager that declares or inherits a method with Pydantic's `@computed_field` raises `IncorrectUsageError` when Python creates the class. In 0.18, `to_dict()`, message payloads and stored rows left such a value out.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Replace the decorator as [Replace `@computed_field` with `@computed`](#replace-computed_field-with-computed) shows. See [Pydantic validators and settings](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A `model_config` that weakens Protean's checks raises**                                        | A domain class raises `IncorrectUsageError` when Python creates it, if its own or an inherited `model_config` changes `extra`, `validate_default` or, on an aggregate, entity, projection or process manager, `validate_assignment`. In 0.18, `extra="allow"` kept undeclared fields on the object.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Remove the setting. Declare a field for each value the class holds, or hold free-form data in a `dict[str, Any]` field. If the class set `validate_default=False`, correct each `default_factory` that returns a value its field refuses. If it set `validate_assignment=False`, correct each assignment that now raises `ValidationError`. Then [correct the stored data](#correct-the-stored-data), because a load refuses a stored value that breaks a field check. [Pydantic validators and settings](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings) lists the refused values.                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **Pydantic field validators and other `model_config` settings are deprecated**                   | A domain class that declares a Pydantic `@field_validator` or `@validator`, or sets any other `model_config` value that differs from Protean's, emits `RemovedInProtean021Warning` when Python creates it. The warning names the class, each validator and each setting. They work until 0.21.0, when such a class raises. `_create_new()` [refuses some of them](#_create_new-refuses-pydantic-hooks-on-the-identifier) from 0.19.0.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Check one value with [`field(validators=[...])`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators). State a rule across fields as an `@invariant` on an aggregate, an entity or a value object. Normalize a value, such as to lower case, in a factory method before you construct the object. [Pydantic validators and settings](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings) states when an inherited validator or setting warns.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Commands, events, queries and projections reject `@invariant` methods**                        | A command, event, query or projection that defines or inherits an `@invariant.pre` or `@invariant.post` method raises `IncorrectUsageError` when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Move a single-field rule into a field constraint, such as `quantity: int = field(min_value=1)`, or `validators=[...]`. Move a rule across fields into the handler, aggregate, query handler or projector that acts on the class. See [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **`atomic_change` checks the status fields of child entities**                                   | On exit, `atomic_change` raises `ValidationError` for an illegal move of a field with `transitions` on a child entity and restores the aggregate and its children. `@apply` handlers and aggregate enrichers run inside such a block, so they raise too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Check each child status assignment in `@apply` handlers and aggregate enrichers against the field's `transitions` map. Run a lone assignment outside a block to get the error at once. See [Transitions in an `atomic_change` block](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#transitions-in-atomic-change).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Projections require their required value objects**                                             | A projection created without a value for a required value object field, such as `price: Price`, raises `ValidationError` keyed on the field name. A column name such as `price_amount` raises `ValidationError`, as [A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object) describes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Pass the value object when the projector constructs the projection. When the value is not known at construction, declare the field as \`price: Price                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A projection with two identifier fields raises**                                               | A non-abstract projection with more than one `identifier=True` field raises `NotSupportedError` when Protean creates the class or the domain registers it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Declare one identifier field built from both values, such as `json.dumps([customer_id, product_id])`. Keep the two values as plain fields to filter on them. See [`Projection`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **A field named `id` must be the identifier**                                                    | An aggregate, entity or projection that declares a field named `id` without `identifier=True` raises `IncorrectUsageError` when Protean creates or registers the class, also with `auto_add_id_field=False`. Commands and events are exempt. A concrete projection that declares its own identifier and subclasses a base projection with no identifier raises `NotSupportedError`, because the base gets the added `id`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Mark `id` with `identifier=True` when it holds the identity, or rename the field, such as to `legacy_id`. Declare a base projection with the class keyword, as in `class Base(Projection, abstract=True):`, or declare the identifier on the base. An abstract projection gets no added `id`. See [Identity errors](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#errors).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A process manager no longer gets an `id` field**                                               | A process manager has no `id` field, and passing `auto_add_id_field` raises `ConfigurationError`. Two instances with no correlation value are unequal. `protean ir check` reports a committed IR as stale for a domain with a process manager.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Read the correlation field, such as `pm.order_id`, in place of `pm.id`, and remove `auto_add_id_field`. An instance started before 0.19 saved its correlation value under `id`, and Protean does not rerun its start handler. If that handler did not assign `order_id`, `pm.order_id` is `None` after the upgrade: declare `id: str = auto(identifier=True)` and keep reading `pm.id` until every such instance has completed. Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)). See [`ProcessManager`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#process-manager).                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Construction takes keyword arguments only**                                                    | Passing a positional argument of any type to an aggregate, entity, value object, command, event, query, projection, process manager or `DAO.create()` raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Merge dicts with \`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Invariant errors carry a plain `dict`**                                                        | A `ValidationError` from an invariant on an existing entity or aggregate carries `messages` as a plain `dict`. Reading an absent key raises `KeyError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Read a key that may be absent with `e.messages.get(key, [])`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **`process(..., asynchronous=True)` inside a Unit of Work waits for the commit**                 | In a `command_processing = "sync"` domain, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None` and runs the command after the commit, when the command has a registered handler. A failure in that command raises `TransactionError` from the caller's `commit()`. In a process manager, that error stops the remaining handler methods for the event, and the transition stays saved. The stored command has `asynchronous` set to `False` in its metadata.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove code that reads the return value inside a Unit of Work. Read the command's changes after the commit, or call `process` without `asynchronous=True`. Catch the command's error as `TransactionError` from `commit()`. The [`command_processing` reference](https://docs.proteanhq.com/dev/reference/configuration/#command_processing) states when Protean handles a command itself.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **An empty single child field of an event-sourced aggregate reads `None`**                       | On an event-sourced aggregate or one of its entities, a single child field, such as \`shipment: Shipment                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | None`, with no child reads `None`in place of`[]`, the same as on an aggregate that is not event-sourced. A child list field with no children still reads `[]\`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **An event-sourced aggregate refuses a field change outside `@apply`**                           | Changing an event-sourced aggregate or one of its entities outside an `@apply` method raises `IncorrectUsageError`. The rule covers a field assignment or deletion, an in-place change to a list, dict or set field, a call that adds or removes a child, and `model_copy(update=...)`. Linking a child under a parent outside its aggregate raises it too. 0.18 accepted the change and did not save it. An identifier, frozen-field or status error outside `@apply` changes from `InvalidOperationError` or `ValidationError` to `IncorrectUsageError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Delete the assignment when the event's `@apply` method sets the field, because a method that sets it before it raises the event raises at the assignment. Otherwise raise an event and change the field in its `@apply` method. In a test, build the state by raising events. `protean check` reports the writes it can match as [`ES_STATE_CHANGED_OUTSIDE_APPLY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-state-changed-outside-apply). The [`Aggregate` reference](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) states the rule.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A handler with no method for a command or query raises `IncorrectUsageError`**                 | A direct call to `_handle` on a command handler or query handler with no method for the message raises `IncorrectUsageError`. `domain.process` and the server are not affected.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Catch `IncorrectUsageError` in place of `StopIteration` around a direct `_handle` call.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`can_transition_to()` raises for an unknown field**                                            | `can_transition_to()` raises `IncorrectUsageError` for a field name the class does not have, such as a misspelled name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Pass the name of a field of the class. For a child's parent field or a value object field, pass the field's own name, such as `order` or `address`, in place of `order_id` or `address_city`. See [Programmatic checking](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#programmatic-checking).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`defaults()` removed**                                                                         | Protean no longer calls a `defaults()` method on an aggregate, entity, value object or projection, so the field it filled keeps its declared default, usually `None`. A `super().defaults()` call raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Move the computation into a factory classmethod named after the domain action, such as `Invoice.issue()`, that returns `cls(...)`. Test the optional argument with `is None`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **A subclass replaces an inherited invariant only with an `@invariant` method**                  | A plain method with the name of an inherited invariant raises `IncorrectUsageError` when Protean registers the class. An `@invariant` method of that name now replaces the parent's rule.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Rename the subclass method to keep the parent's rule. Mark it with `@invariant.pre` or `@invariant.post` to replace the rule. In a value object, use `@invariant.post`. See [Inherited invariants](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#inherited-invariants).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Two `$any` methods on one event handler raise at `domain.init()`**                             | An event handler with more than one `@handle("$any")` method, inherited methods included, raises `IncorrectUsageError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Merge the logic into one `@handle("$any")` method. See [`EventHandler`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#event-handler).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **`init()` leaves out the classes of an earlier load of a file**                                 | After a module of a domain is reloaded in one process, `init()` leaves out the earlier classes and emits a `RuntimeWarning`. It raises `IncorrectUsageError` when the domain, or a module that was not reloaded, still refers to an earlier class or to the closed earlier domain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Close the domain, then reload each of its modules, the module that creates the domain included, or restart the process. The [registration guide](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#reloading-a-domains-modules) shows the steps, and [Reloaded modules](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#reloaded-modules) lists each case that raises.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`init()` leaves out a class whose class statement raised**                                     | `init()` registers only the classes whose class statement finished, so the first error of a class statement is no longer hidden by a second one from `init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | None. Code that forced a garbage collection or kept the class outside the domain folder to avoid the second error can drop that step.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **An aggregate or entity that names a replaced entity raises at `domain.init()`**                | When a later entity of the same name replaces an entity class, `domain.init()` raises one `ConfigurationError` that lists each field, field annotation or option of an aggregate or entity that holds the replaced entity. `Domain.check()` raises the same error. A reference to a replaced class of another element type keeps the replaced class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Delete the earlier class statement, or declare the class that names it after the later class. A string reference such as `list["LineItem"]` names the class the registry holds.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **Events and commands compare by id and payload**                                                | Two events or commands compare equal only with the same class, message id and payload, so `PlaceOrder(order_id="1") == PlaceOrder(order_id="2")` is `False`. `hash()` raises on a payload JSON cannot encode.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Compare `_metadata.headers.id` to match messages by id alone. See [Messages](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#messages).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A command's message id is a UUID4**                                                            | Each command gets a UUID4 message id in `metadata.headers.id`. An event's `causation_id`, the span attribute `protean.command.id` and the CloudEvents `id` carry that UUID4.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Read the aggregate identifier from the command's identity field, such as `command.order_id`, or from `metadata.headers.stream`. See [Message IDs](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#message-ids).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`part_of` must name the right kind of element**                                                | An element whose `part_of` names the wrong kind of element raises `IncorrectUsageError` when it registers. A `part_of` string that names the wrong kind makes `domain.init()` raise `ConfigurationError`, which reports the reference as unresolved. A domain service is the exception: Protean checks only that its `part_of` has two or more entries. An entity tied to an abstract aggregate raises `IncorrectUsageError` too. An entity chain that loops back on itself makes `domain.init()` raise `ConfigurationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Point `part_of` at a kind of element the element accepts. The `IncorrectUsageError` message names the kinds it accepts. Check a `part_of` string against the same kinds. See [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **A sync handler runs with its event as the current message**                                    | Under `event_processing = "sync"`, each event handler, process manager and projector runs with the event it handles as `g.message_in_context`. An event or command that the handler raises or dispatches stores the handled event's `headers.id` as its `causation_id` and the event's `correlation_id`. In 0.18 it took the IDs of the command that raised the event, or started a new `correlation_id` when no command did. It no longer inherits that command's deadline or `origin_stream`, and a dispatched command takes the event's stream as its `origin_stream`. A version-conflict retry no longer stops at that deadline. A failed invariant or a domain exception in a sync handler run outside a command logs to `protean.security`.                                                                                                                                                                                                                                                                                                                                                                                                                                               | Update queries and tests that expect the 0.18 sync causation chain. The chain now matches async processing. [Message IDs](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#message-ids) states where each ID comes from, and [ADR-0053](https://docs.proteanhq.com/dev/adr/0053-run-each-sync-event-handler-under-its-event/index.md) records the rule.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **List, dict and set values of value objects and messages refuse in-place changes**              | On a value object, an event, a command or a query, an in-place change to a list, dict or set field value raises `IncorrectUsageError`, at any depth and with the message that assignment to the field raises. So does assigning a field of an event, a command or a query built with `model_construct()`. A nested value that a process manager takes from one can raise it too. `type(swatch.colors) is list` returns `False`, and a serializer that selects by exact type rejects the value, so `yaml.safe_dump(swatch.colors)` raises `RepresenterError`. A tuple or an `OrderedDict` in a `List()` field with no `content_type` is stored as it is.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Build the new value and create a new element with it. On a value object, call `replace()`, as in `swatch.replace(colors=[*swatch.colors, "blue"])`. To change a copy, call `list()`, `dict()`, `set()` or `copy.copy()` on the value, or `copy.deepcopy()` to change nested values too. Use `isinstance()` in place of `type(...) is list`, `type(...) is dict` or `type(...) is set` checks on these values. Pass `to_dict()` output, or a `copy.deepcopy()` of the value, to a serializer that selects by exact type. [In-place changes](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) lists the process manager cases and the calls that still change the value.                                                                                                                                                                                                                                                                                                                                                                             |
| **A second `init()` logs no warning for generated classes**                                      | A test or an alert that expects a "Replacing Element" warning for a class Protean generates, such as `DefaultOutbox`, no longer finds one after a second `domain.init()`. In 0.18, the `protean.domain.registry` logger wrote this record at `WARNING`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Remove the check, or set the [`protean.domain.registry`](https://docs.proteanhq.com/dev/reference/logging/#proteandomainregistry) logger to `DEBUG` and look for the record at that level.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Application code cannot set the state flags of an entity**                                     | Calling `mark_new`, `mark_saved`, `mark_changed` or `mark_destroyed` on the `state_` of an entity or a projection raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Delete the call in application code. A new entity is already new, and assigning a field marks a stored entity changed. Save a state-stored aggregate or a database-backed projection through its repository to mark it saved, in a test too. Call `items.remove(item)` and save the aggregate to delete a child. An event-sourced aggregate, its entities and a cache-backed projection stay new after a save. In a database adapter, call `mark_retrieved()` on each entity the adapter loads itself. See [Entity state tracking](https://docs.proteanhq.com/dev/concepts/internals/query-system/#entity-state-tracking).                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`domain.init()` raises for a subfolder it cannot read**                                        | `domain.init()` raises `PermissionError` when the process cannot list or search the domain folder, or a subfolder at any depth that `init()` does not skip. A folder that the process can list and cannot search (mode 444) raises the error too. Python 3.14 and later give the same result as 3.12 and 3.13. The error is also raised when the process cannot search a folder above the domain folder, and when a marker file such as `domain.toml` in a subfolder that `init()` does not skip is a link whose target the process cannot reach. `domain.check()` raises the same errors. In 0.18, `domain.init()` raised nothing for a mode 444 subfolder, or for an unreadable folder deeper than the first level. It also raised nothing for a mode 444 domain folder when `root_path` named the folder itself.                                                                                                                                                                                                                                                                                                                                                                             | Correct the permissions of the folder that the error names. For a link, correct the permissions on the path to its target. If a subfolder holds no domain code, you can also move it out of the domain folder or start its name with `.`. [Skipped folders](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#skipped-folders) lists the folders that `domain.init()` leaves out.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **mypy with the plugin reports values that break the identity type, a shared type or `choices`** | With `protean.ext.mypy_plugin` enabled, mypy gives the `id` that Protean adds the type of the domain's `identity_type`. In 0.18 the type was always `str`. mypy also reports an `auto()` field whose annotation does not match the `identity_type`. A field annotated with a shared type, such as `OrderId` from `type OrderId = str`, has that shared type unless its `choices` list gives it a `Literal` type. mypy reports a value read from a field of one shared type and given to a field of another. It reports a plain `str` given to a variable, a return value or a function argument that is annotated with a shared type. A variable with no annotation takes the type of the field it is read from. When that is a shared type, mypy also reports a plain value given to the variable later. A `choices` list written in a field's own `field()` call gives the field a `Literal` type when every item is a `str`, `int` or `bool` literal of the annotated type. For a field with a `Literal` type, mypy reports a value outside the list and a `str` variable given to the field. The field keeps its annotated type when the list is held in a name or is inside a shared type. | Annotate an `auto()` field with the type that the error names. Pass a value of the shared type that the field names. Annotate a function argument or a variable that takes any string as `str`. Give a field with `choices` one of its values, and annotate a variable that holds one with `Literal`. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#mypy-plugin) describes each check.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

### Fields

| What changed                                                                                         | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ---------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **A `bytes` field reads text as base64, and `to_dict()` writes JSON forms**                          | A `bytes` field reads a `str` as strict standard base64 and raises `ValidationError` on text that is not valid base64. `to_dict()` and message payloads write `time`, `timedelta` and `bytes` values as text and a `set` as a list.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Pass `bytes`, such as `"hello".encode()`, or base64 text to a `bytes` field. Read `to_dict()` output in the [JSON forms](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms), or pass the dict to the element's [`from_dict` with `rebuild=True`](#a-load-checks-every-stored-value).                                                                                                                                                                                                                                                                                                                          |
| **Choices must match the field's type**                                                              | A field whose choices mix types, include `None`, or hold a subclass of the field's type raises `IncorrectUsageError` when Protean creates the class. `choices` on a `list` or a `dict` field raises too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Give each choice the field's type, as in `rate: float = field(choices=[1.0, 0.5])`. Leave out `None`. For an Enum over integer values, annotate the field with the Enum. See [`choices`](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices).                                                                                                                                                                                                                                                                                                                                                                         |
| **A field with `choices` reads text as the field without them does**                                 | The text of a choice, such as `"2.0"` for `Decimal("2.00")`, is accepted, and the field holds the choice. In 0.18, a `time`, `date`, `timedelta`, `Decimal`, `int`, `float`, `bool` or `IntEnum` field raised `ValidationError` for it. The change also covers list items, set items and dict values. A `timedelta` field still refuses [text with a negative day count and a time](#a-timedelta-field-refuses-text-with-a-negative-day-count-and-a-time).                                                                                                                                                                                                                                                                  | Change each test or caller that expects `ValidationError` for the text of a choice. To refuse text, check the type before you pass the value. [`choices`](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices) lists the fields that still refuse text.                                                                                                                                                                                                                                                                                                                                                                |
| **A `timedelta` field refuses text with a negative day count and a time**                            | A `timedelta` field raises `ValidationError` for text such as `"-1 day, 1:00:00"`, alone and as a list item, a set item or a dict value. An `update_all()` that sets the field raises it too. In 0.18, the field held 25 hours back for that text, and Python's `str()` writes the same text for 23 hours back. A default that is such text raises `IncorrectUsageError`, unless the field has a `before`, `wrap` or `plain` Pydantic validator.                                                                                                                                                                                                                                                                            | Pass a `timedelta`, or its ISO 8601 text, such as `"-PT23H"`. When you kept such text in a `str` field of an aggregate or an event, find the program that wrote it. Replace `"-1 day, 1:00:00"` with `"-PT23H"` when Python's `str()` wrote it, and with `"-P1DT1H"` when the writer meant 25 hours back. [Text for a `timedelta` field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#text-for-a-timedelta-field) lists the fields that skip the rule.                                                                                                                                                              |
| **`list` and `dict` enforce `max_length` and `min_length`**                                          | A `list` or `dict` field raises `ValidationError` on create and on update for a value outside its `max_length` or `min_length`. An invalid bound raises `IncorrectUsageError` when Protean creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Raise the bound to the largest count the field must hold, or remove the keyword. Correct an invalid bound by [the rules for the two keywords](https://docs.proteanhq.com/dev/reference/fields/arguments/#max_length-and-min_length).                                                                                                                                                                                                                                                                                                                                                                                                  |
| **An identifier declared with `field()` follows the identifier rules**                               | `field(identifier=True)` raises `IncorrectUsageError` when Protean creates the class for an annotation other than `str`, `int` or `uuid.UUID`, for `None` in the annotation, or for a `default`. Protean no longer generates its value: the constructor and `_create_new()` raise `ValidationError` without it.                                                                                                                                                                                                                                                                                                                                                                                                             | Annotate the identifier as `str`, `int` or `uuid.UUID` with no `None`, and remove the `default`. Pass the value, or give the field a `default_factory` that returns a new identity. See [the identifier rules](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifiers-declared-with-field).                                                                                                                                                                                                                                                                                                                           |
| **`_create_new()` refuses Pydantic hooks on the identifier**                                         | `_create_new()` raises `IncorrectUsageError` on an aggregate with a Pydantic `@field_validator` or `@validator` on the identifier or `"*"`, or with a `model_config` that differs from the one Protean sets. In 0.18, it skipped both.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Remove the setting and every such validator, [inherited ones too](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#errors). Check the identity with `field(validators=[...])`, or with `auto(identifier=True, validators=[...])` if Protean generates it. Normalize it in the factory method before you pass it to `_create_new()`.                                                                                                                                                                                                                                                                                 |
| **Surrogate `auto()` fields read the identity settings**                                             | An `auto()` field without `identifier=True` generates its value from the domain's identity settings. The default domain still generates UUID text. A custom strategy, function or type can give another value.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Check code and stored data that depend on the UUID form. Pass an explicit surrogate key when an existing record must keep its value. See [`auto()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto).                                                                                                                                                                                                                                                                                                                                                                                                             |
| **A plain type annotation builds a Protean field**                                                   | A plain annotation, such as `name: str`, builds a Protean field. A `str` field with no \`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | None`refuses`""`, and an `int`or`float`field refuses`True`and`False\`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **A rewritten field on a plain mixin becomes a field of the element**                                | Protean 0.18 builds no field from a field function on a plain mixin, a class that is neither a Protean element nor a Pydantic model. `protean upgrade` rewrites `title = String(required=True)` there as `title: str`. `class Memo(NoteMixin, Aggregate)` then has the field, and `Memo()` raises `ValidationError` without a value for a required one. A field declared `field(identifier=True)` replaces the added `id`.                                                                                                                                                                                                                                                                                                  | Delete the declaration from the mixin where the element must not have the field. Where you keep it, add the field's column to the element's table, and pass each required field. See [the rules for a mixin's `field()`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style).                                                                                                                                                                                                                                                                                                                          |
| **A field on the element replaces a plain mixin's default**                                          | With `note: str = "hi"` on a plain mixin, \`note: str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | None = None`on the element class now gives`None`, where 0.18 gave `"hi"`. With `note: str = field()`on the element class, a call without`note`raises`ValidationError\`.                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Building an entity with a `timestamp()` field before `domain.init()` raises**                      | `protean upgrade` rewrites `DateTime(auto_now_add=True)` and `DateTime(auto_now=True)` as `timestamp()`. Building an entity with a `timestamp()` field raises `IncorrectUsageError` before `domain.init()` when a `part_of` in its chain of parents names a class by string. It also raises while a class in that chain is not registered.                                                                                                                                                                                                                                                                                                                                                                                  | Call `domain.init()` before you build the entity, such as in a test fixture. When a module that `domain.init()` imports builds the entity at module level, `domain.init()` itself raises the error. Move that code into a function, and call the function after `domain.init()`. See [`timestamp`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp).                                                                                                                                                                                                                                                         |
| **A field annotation outside the legal list raises**                                                 | A field annotation outside the legal field types, such as `dict`, `Any`, `tuple[int, int]`, \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | str`or`Annotated[int, Field(...)]`, raises `IncorrectUsageError\` when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A field that names an entity or an aggregate raises**                                              | A field that names an aggregate raises `IncorrectUsageError` on every element. A field that names an entity raises it on a process manager, command, event, value object, projection or query. The check also reads the value of a `type` statement, such as `type Buyers = list["Customer"]`. A quoted name can raise later, at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                           | Hold the aggregate's identifier, such as `customer_id: str`, or declare a value object with the fields the element needs. [Legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types) says which one fits each element. Update a test that matches the old message text, such as "can only contain basic field types" or "Value Objects cannot have associations".                                                                                                                                                                                                                        |
| **Numeric bounds must be finite numbers**                                                            | A `min_value`, `max_value`, `greater_than` or `less_than` that is NaN, infinite or [too large](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#float) raises `ValidationError` keyed on the bound when Python creates the class.                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Delete a `min_value` of minus infinity or a `max_value` of plus infinity. Replace any other non-finite bound with the finite number you meant, or delete it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **`dict` fields accept only JSON content**                                                           | A free-form dict field, such as one annotated `dict[str, Any]`, raises `ValidationError` at construction and on assignment for [content JSON cannot hold](https://docs.proteanhq.com/dev/reference/fields/container-fields/#dict), such as a `datetime`, `Decimal`, set, tuple, enum member, non-finite float or non-`str` key.                                                                                                                                                                                                                                                                                                                                                                                             | Convert each value before you assign it, as in `datetime.now().isoformat()`, `str(Decimal("9.99"))` or `Status.OPEN.value`. Write each key as a `str`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Free-form JSON annotations accept only JSON content**                                              | A field annotated `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or \`dict[str, Any]                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | list[Any]`, also on a plain mixin, raises `ValidationError`for content JSON cannot hold. The rule skips a mixin field that the element takes from a Pydantic model outside Protean. An enricher that returns such a value makes`raise\_()`or`domain.process()\` raise.                                                                                                                                                                                                                                                                                                                                                                |
| **An error inside a `dict` value names its key**                                                     | An error inside a `dict` value starts with the value's key in `repr` form, as in `item 'home':`. An error on a `dict` key names no item.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Compare the message with the new text, or match only the text after the `item '<key>':` start.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Transition maps raise on commands, events and queries, and bind projections and process managers** | A `transitions` map on a command, event or query, or `transitions={}` on a value object, raises `IncorrectUsageError` when Python creates the class. A projection or process manager refuses a move outside its map with `ValidationError`. `transitions={}` makes every state terminal.                                                                                                                                                                                                                                                                                                                                                                                                                                    | Drop the map on a command, event, query or value object. On a projection or process manager, add each missing move to the map. Remove `transitions={}` where every change was meant to pass. See [Enum fields and `transitions`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#status).                                                                                                                                                                                                                                                                                                                              |
| **A transition map refuses a state outside its Enum**                                                | A `transitions` map that names a state outside the field's Enum, or a member of another Enum, raises `IncorrectUsageError` when Python creates the class. A value that is not a mapping from each state to a list of states raises too.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Correct each state to a member of the field's Enum, or remove it. Remove a `transitions` value that is not a mapping, such as `[]`. See [the rules for a `transitions` map](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#transitions-on-field).                                                                                                                                                                                                                                                                                                                                                                     |
| **A field default of the wrong type raises**                                                         | A default that the field rejects raises `IncorrectUsageError` when Protean creates the class. A `default_factory` that returns such a value raises `ValidationError` keyed on the field name when the object is created. A `str` field with `sanitize=True` stores its default sanitized.                                                                                                                                                                                                                                                                                                                                                                                                                                   | Give each default the field's type, as in `code: str = "5"`, `day: date = field(default_factory=date.today)` and `ref: str = field(default_factory=lambda: str(uuid4()))`. Declare a field with a `None` default as \`note: str                                                                                                                                                                                                                                                                                                                                                                                                       |
| **A validator's `ValueError` on a value object field is reported under the field name**              | A validator's `ValueError` on a field that holds an object, such as a value object field, is reported under the field name. Assignment and `_update_data` raise `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Catch `ValidationError` around assignments and `_update_data` calls. Read `e.messages["<field>"]` in place of `e.messages["_entity"]`. [`validators`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators) says which fields report every failing validator.                                                                                                                                                                                                                                                                                                                                                        |
| **A child's parent field raises for an object of the wrong class**                                   | Assigning or passing an object of another class to a child's parent field, such as `comment.post`, raises `ValidationError` keyed `_entity`. An [empty value](https://docs.proteanhq.com/dev/reference/fields/association-fields/#reference) passes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Assign an instance of the target class, or set the shadow attribute, such as `post_id`, to its identifier. Catch `ValidationError` in place of `AssertionError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A child entity field raises `ValidationError` for text or a number**                               | Assigning or passing text or a number to a child entity field, as in `Department(dean="x")` or `University(departments=["x"])`, raises `ValidationError` keyed `_entity`. In 0.18 it raised `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Catch `ValidationError` in place of `AttributeError`. See [Children given as dicts](https://docs.proteanhq.com/dev/reference/fields/association-fields/#children-given-as-dicts).                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **Field validator errors carry a plain `dict` with dotted keys**                                     | A field validator's `ValidationError` gives `e.messages` as a plain `dict[str, list[str]]`. A list goes under the field name, and each key of a dict joins the field name with a dot, as in `{'t.code': ['has x']}`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Read the messages under the field name or the dotted key. Read a key that may be absent with `e.messages.get(key, [])`. See [`validators`](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators).                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A dict passed to `from_dict` for a child entity gets dotted error keys**                           | The `ValidationError` that `from_dict` raises for the dict of a single child entity has the outer field name in each key, such as `child.code`. An item of a child list keeps the plain key. The constructor [refuses the dict](#a-constructor-refuses-a-dict-where-an-object-is-expected). A value object field declared by its annotation adds no prefix, and neither does an invariant of the child entity.                                                                                                                                                                                                                                                                                                              | Read `e.messages["child.code"]` in place of `e.messages["code"]` for a single child entity. For a value object, read the name of the field inside it, such as `e.messages["address"]`. See [the keys of a nested error](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#one-error-for-the-whole-tree).                                                                                                                                                                                                                                                                                                         |
| **A plain value over an inherited field keeps the field's rules**                                    | A plain value with no annotation, such as `label = "x"` in the class body or on a plain mixin, now replaces only the default of an inherited field. With Pydantic 2.13 and later, 0.18 dropped the field's other options, so `Child(label="abcdef")` passed over `label = String(max_length=3)`. It now raises `ValidationError`. A value [that the field does not take](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-values-over-inherited-fields) raises `IncorrectUsageError` when Protean creates the class, or later when the annotation holds an unresolved name. A mixin listed after a base replaces a default that the base took from another mixin, where 0.18 kept the base's default. | Give the field a value that it accepts. For other rules, declare the field on the subclass with its annotation, as in `label: str = field(default="abcdef", max_length=6)`. For a `list`, `dict` or `set`, use `tags: list[str] = field(default_factory=lambda: ["a"])`. Rename a function or a class that has the name of a field. Replace a Pydantic `Field(...)` with its plain value. Remove a value over a child field, a `timestamp()` field or an identifier. To keep the default of the earlier mixin, set it in the body of the subclass.                                                                                    |
| **Field defaults are checked when the class is created**                                             | A `list`, `dict` or `set` default, a function or class as the default, or a default the field rejects raises `IncorrectUsageError` when Protean creates the class. Some raise [later](https://docs.proteanhq.com/dev/concepts/internals/field-system/#timing-of-the-default-checks) when the annotation holds an unresolved name. `field(default_factory=f)` raises it when `f` has a parameter with no default.                                                                                                                                                                                                                                                                                                            | Use `field(default_factory=...)` for a mutable or computed default, and give a default the field accepts, such as \`note: str                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **`error_messages` texts are keyed by the argument that declares the check**                         | An `error_messages` key that names no check of the field, a text with an unknown placeholder or a literal brace raises `IncorrectUsageError` when the class is created. A field's `error_messages` text now replaces the default message.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Rename `invalid` to `type` and `invalid_choice` to `choices`. Remove keys for checks the field does not declare. Write `{{` and `}}` for a literal brace. See [`error_messages`](https://docs.proteanhq.com/dev/reference/fields/arguments/#error_messages).                                                                                                                                                                                                                                                                                                                                                                          |
| **`StdlibDatetime` and `OptionalStdlibDatetime` are removed**                                        | Importing `StdlibDatetime` or `OptionalStdlibDatetime` from `protean.utils` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Annotate the field `datetime` or \`datetime                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`Outbox`, `ProcessedMessage` and `MessageHeaders` store times in UTC**                             | A time given with another offset, such as `+05:30`, reads back as the same instant in UTC. A time given with no offset reads back as UTC. Comparing it with a `datetime` that has no offset raises `TypeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Compare the instant, and give the other `datetime` an offset. Code that read the original offset from one of these fields stores the offset in a field of its own. See [`datetime`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime).                                                                                                                                                                                                                                                                                                                                                                         |
| **`Outbox` and `ProcessedMessage` refuse an empty string**                                           | Building an `Outbox` with `id`, `message_id`, `stream_name`, `type`, `status` or `target_broker` set to `""`, or a `ProcessedMessage` with `id`, `message_id` or `handler` set to `""`, raises `ValidationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Pass the value. Where `[outbox] broker` is `""` or `external_brokers` holds `""`, name a configured broker. Protean fills the other fields of the rows it writes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A dict field cannot be unique**                                                                    | `domain.init()` raises `IncorrectUsageError`, on every database, for `unique=True` on a field that can hold a dict, and for an `Index` with `unique=True` over one. In 0.18, `domain.init()` accepted both. SQLite and the memory database stored a unique `dict[str, int]` field.                                                                                                                                                                                                                                                                                                                                                                                                                                          | Hold the keys that must be unique in a [value object with required fields](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique), and declare the value object field on the aggregate, entity or projection itself with `unique=True`. When the keys are not known in advance, remove `unique=True`. For an existing table or a custom database model, see [Replace a unique dict field in an existing table](#replace-a-unique-dict-field-in-an-existing-table).                                                                                                                                                        |
| **A unique value object needs required, plain fields**                                               | `domain.init()` raises `IncorrectUsageError`, on every database, for a value object field with `unique=True` when a field of the value object accepts `None`, holds a collection or another value object, or is annotated `str` with no `max_length`. SQL databases now enforce the uniqueness, as [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint) describes.                                                                                                                                                                                                                                                                                                         | Make each field that [the rule](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) names required, and give each `str` one a `max_length`. Or move the fields that identify the value into a value object of their own. For an existing table, follow the steps in that section.                                                                                                                                                                                                                                                                                                                                      |
| **A field takes no identity settings of its own**                                                    | `Auto` took `identity_strategy`, `identity_function` and `identity_type`. `auto()` raises `TypeError` for each of them, and generates its value from the domain's identity settings.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Set the strategy, the function and the type [on the domain](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy). For one field that needs another generator, declare the type in the annotation and pass the function as `field(default_factory=...)`.                                                                                                                                                                                                                                                                                                                                                         |
| **A list or set field cannot be unique**                                                             | `domain.init()` raises `IncorrectUsageError`, on every database, for `unique=True` on a list or set field, and for an `Index` with `unique=True` over one or over a nested value object that holds one. In 0.18, `domain.init()` accepted each of them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | When a list has a fixed number of parts, such as a start and an end, hold them in a [value object with required fields](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique), and declare the value object field on the aggregate, entity or projection itself with `unique=True`. To refuse a repeated member, store one record per member with a composite unique index, such as `Index("team_id", "user_id", unique=True)`. When neither fits, remove `unique=True`. For an existing table, see [Replace a unique list or set field in an existing table](#replace-a-unique-list-or-set-field-in-an-existing-table). |
| **A quoted name that means two classes raises**                                                      | A `type` statement can quote a class name, as in `type Places = list["Address"]`. When the module of the statement and the code that uses `Places` bind `Address` to different classes, the class statement or `domain.init()` raises `IncorrectUsageError`. The return annotation of a `@computed` method follows the same rule.                                                                                                                                                                                                                                                                                                                                                                                           | Rename one of the two classes. After a rename, import the class that the statement quotes into the module that uses `Places`, unless the domain registers that class. When one class comes from a package, write `from sdk import Address as SdkAddress` beside `from shared import Address`. [Quoted names in a shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#quoted-names-in-a-shared-type) lists the places that Protean searches.                                                                                                                                                                 |
| **Fields are declared by annotation only**                                                           | Importing `String`, `Text`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `List`, `Dict`, `Status`, `Auto`, `Identifier`, `HasMany`, `HasOne`, `Reference`, `Field` or `FieldBase` from `protean.fields` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Run `protean upgrade <path>`, then change by hand each form it lists. See [The type-named field functions are removed](#the-type-named-field-functions-are-removed).                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

### Server

| What changed                                                                   | Error or symptom                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **The server stops when an outbox table is missing**                           | With the outbox on, the server stops at startup with `ConfigurationError` when a managed database provider has no outbox table.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Run `protean db setup` before you start the server. On a database under migrations, run `protean db migrate` and `protean db upgrade`. The [`outbox` reference](https://docs.proteanhq.com/dev/reference/configuration/#outbox) lists the providers that need the table.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Outbox retries follow every `[outbox.retry]` setting**                       | The first retry of a failed publish waits half as long as in 0.18. The longest wait is 60 seconds by default, where 0.18 stopped at 3600. The outbox processor raises `ConfigurationError` at startup for an unknown key or an out-of-range value under `[outbox.retry]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Set `base_delay_seconds`, `backoff_multiplier` and `max_backoff_seconds` to the schedule you want, and `jitter = false` for exact waits. Correct or remove each key the startup error names. The [`outbox` reference](https://docs.proteanhq.com/dev/reference/configuration/#outbox) gives the wait after each failure and the range of each key.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **The server runs async commands under stream subscriptions**                  | With the outbox on, the server runs the handler of every command submitted for asynchronous processing. In 0.18 a command was stored and never ran when a stream subscription read its stream category. `domain.process()` can raise `TransactionError` or `ValidationError` for such a command.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Upgrade the server with the application. Submit again each command that never ran and is still needed. Leave out the commands in a stream category that an event store subscription read, because 0.18 ran them and a second submission runs them twice. Give a command a new idempotency key if it had one, because 0.18 recorded the old key as `success` and a repeat of that key is not queued. Before the upgrade, remove any code that repeats the work of an async command that never ran. See [Asynchronous commands](https://docs.proteanhq.com/dev/reference/server/subscription-types/#stream-asynchronous-commands) for the two errors, and [StreamSubscription Options](https://docs.proteanhq.com/dev/reference/server/configuration/#streamsubscription-options) for the settings that the command handlers of a stream category share.                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **Outbox reconcile rejects an unknown provider**                               | When the domain has an outbox, `reconcile_outbox()` raises `ConfigurationError` for a provider with no outbox. `protean outbox reconcile --provider` prints the message on stderr and exits 2.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Correct the provider name, or catch `ConfigurationError` where the provider may have no outbox. See [`protean outbox reconcile`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Deleting an absent broker raises `KeyError`**                                | `del domain.brokers[name]` for a name that is not configured raises `KeyError` naming the key, before and after `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Use `pop()` with a default, as in `domain.brokers.pop("notifications", None)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Idle event-store subscriptions wait up to 1 second between reads**           | A new event in an idle category can take up to 1 second longer to reach its handler, and shutdown up to 1 second longer.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Set `max_tick_interval = 0` under `[server.event_store_subscription]` to keep the wait at `tick_interval`, as in 0.18. With the default `tick_interval` of 0, the subscription then reads again at once after an empty read. [Idle backoff](https://docs.proteanhq.com/dev/reference/server/subscription-types/#eventstore-idle-backoff) describes how the wait grows.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **`domain.caches` and `cache_for()` return a `Cache`**                         | `isinstance(domain.caches[<name>], RedisCache)` is false, and adapter attributes such as `.r` are absent. The same holds for `domain.cache_for(Projection)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Get the native client with `cache.get_connection()` and the adapter with `cache._adapter`. Pass `ttl` to `add` or `set_ttl` per call. The [cache interface](https://docs.proteanhq.com/dev/reference/adapters/cache/#interface) lists the methods.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **`flush_all()` is now `clear()`**                                             | Calling `flush_all()` on a cache or a cache adapter raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Call `clear()`, as in `domain.cache_for(OrderSummary).clear()`. A custom cache adapter implements `clear()`. See the [cache interface](https://docs.proteanhq.com/dev/reference/adapters/cache/#interface).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`IdempotencyStore.flush()` preserves unrelated Redis keys**                  | After `IdempotencyStore.flush()`, other keys remain in the Redis database.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Delete unrelated keys separately, or clear the whole database with your own Redis client. The [`idempotency` reference](https://docs.proteanhq.com/dev/reference/configuration/#idempotency) names the prefix that `flush()` deletes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **An async command's idempotency key is `accepted` until a worker handles it** | With `command_processing = "async"`, `domain.idempotency_store.check(key)` returns the status `accepted` until a worker handles the command. 0.18 recorded `success` before any handler ran. A result that 0.18 recorded as `True` is now the command's position, or is absent.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Accept both `accepted` and `success` where code reads the status to find a submitted command. Wait for `success` where it needs a handled command. Update code that compares the result with `True`. The [`idempotency` reference](https://docs.proteanhq.com/dev/reference/configuration/#idempotency) gives each status and its result.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **A cache's config no longer gains a `"cache"` key**                           | Reading the `"cache"` key of `domain.config["caches"][<name>]` raises `KeyError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Read the `"provider"` key, or check [`domain.caches[<name>].capabilities`](https://docs.proteanhq.com/dev/reference/adapters/cache/#capabilities) for the behaviour you need.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Import `Caches` from `protean.infra`**                                       | Importing `Caches` from `protean.adapters.cache` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Import it with `from protean.infra import Caches`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **A rebuild of every projection checks caches first**                          | `protean projection rebuild` without `--projection` and `domain.rebuild_all_projections()` raise `NotSupportedError` when a cache-backed projection has a projector and its cache lacks `CacheCapabilities.PATTERN_MATCH`. No projection is truncated.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Rebuild the other projections one at a time with `--projection`, or move that projection to a cache that supports `PATTERN_MATCH`. See [Truncate projection data](https://docs.proteanhq.com/dev/reference/cli/data/projection/#2-truncate-projection-data).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **`domain.brokers` returns `Broker` services**                                 | Reading an adapter-only attribute such as `redis_instance` or `conn_info` on `domain.brokers[name]` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Call the methods of the `Broker` service, such as [`publish`](https://docs.proteanhq.com/dev/reference/adapters/broker/#publishing-messages) and the [dead letter queue methods](https://docs.proteanhq.com/dev/reference/adapters/broker/#dead-letter-queues). For the Redis client, call [`get_connection()`](https://docs.proteanhq.com/dev/reference/adapters/broker/#native-client). A broker adapter subclasses `BrokerPort` and implements the public methods (`publish`, `read`, `ack` and the rest) in place of the underscore hooks.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **`Brokers` moved to `protean.infra`**                                         | `from protean.adapters.broker import Brokers` raises `ImportError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Import `Brokers` from `protean.infra`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **Broker `health_stats()` is now `health()`**                                  | Calling `health_stats()` on `domain.brokers[name]` fails. The two Redis brokers count `total_messages` on fewer streams.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Call `domain.brokers[name].health()`. It returns the same keys, which [Health Checks](https://docs.proteanhq.com/dev/reference/adapters/broker/#health-checks) lists. A custom adapter implements `health()` and returns a `BrokerHealth` record in place of a dict.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **Broker `info()` is now `consumer_groups()`**                                 | `domain.brokers[name].info()` raises `AttributeError` and has no public replacement. `protean subscriptions status` reports an inline-broker subscriber as `lagging` while a delivered message waits for its acknowledgement.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Remove calls to `info()` on the service. A custom adapter implements `consumer_groups()`, which returns a dict of `ConsumerGroupInfo` keyed by group name. The [status values](https://docs.proteanhq.com/dev/reference/cli/runtime/subscriptions/#status-values) define `lagging`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **Broker `read()` takes `limit`**                                              | Passing `no_of_messages=` to a broker's `read()` fails.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Rename the argument to `limit`: `broker.read("orders", "billing", limit=10)`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **The Redis broker reads pending messages before new ones**                    | A nacked or reclaimed message comes back on the next tick, before new messages. Code that reads and never acks gets the same pending messages back once `limit` or more are pending.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Ack each message after you handle it. Fix a failing dead-letter publish, because `messages_per_tick` or more pending messages then stop new-message handling. The [Redis broker reference](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/#capabilities) gives the order.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Broker `read_blocking()` and `read_blocking_streams()` take `limit`**        | Passing `count=` to `read_blocking()` or `read_blocking_streams()` fails. A broker that declares `BLOCKING_READ` without subclassing `BlockingReadPort` raises `ConfigurationError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Rename `count` to `limit`. A custom broker that declares `BLOCKING_READ` or `ENTERPRISE_STREAMING` subclasses `BlockingReadPort` and implements `read_blocking` and `read_blocking_streams`. See [Capability Ports](https://docs.proteanhq.com/dev/reference/adapters/broker/#capability-ports).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Broker partition methods move to `PartitioningPort`**                        | `domain.brokers[name]` has no public partition methods. A broker that declares `STREAM_PARTITIONING` without subclassing `PartitioningPort` raises `ConfigurationError` at `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Check `BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities`, then call `partition_keys` on `broker._adapter`. A custom broker subclasses `PartitioningPort` and implements the methods of the [partitioning contract](https://docs.proteanhq.com/dev/reference/adapters/broker/partitioning/index.md).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`retention_maxlen` is removed**                                              | A `retention_maxlen` key in server config is ignored, a profile that sets it raises `ConfigurationError` at startup, and `retention_maxlen=` in code raises `TypeError`. Each subscription now trims its stream after every batch, so a handler added in a later deploy does not see entries already trimmed.                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Delete every `retention_maxlen` setting and argument. Delete a consumer group whose handler is gone with `XGROUP DESTROY`, because a group that never read stops every trim of its stream. [Stream retention](https://docs.proteanhq.com/dev/reference/server/subscription-types/#stream-retention) states which entries the trim removes and which streams it skips.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Broker `ack()` and `nack()` take `message_id`**                              | A call to `ack()` or `nack()` that passes `identifier=` by keyword raises `TypeError`. A call that passes the argument by position works unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Rename the keyword `identifier=` to `message_id=`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Broker `redis_instance` is replaced by `get_connection()`**                  | Reading `redis_instance` on `domain.brokers[name]` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Call `domain.brokers[name].get_connection()`. See [Native client](https://docs.proteanhq.com/dev/reference/adapters/broker/#native-client) for what each broker returns.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Broker `_data_reset()` is now `clear()`**                                    | Test cleanup that calls `_data_reset()` on a broker raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Call `clear()` on each broker. A custom adapter implements `clear()` in place of `_data_reset()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Broker `ensure_connection()` is now `reconnect()`**                          | A call to `domain.brokers[name].ensure_connection()` raises `AttributeError`. The `Broker` service has no public `reconnect()` either.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Drop the call, because the service [reconnects and retries](https://docs.proteanhq.com/dev/reference/adapters/broker/#error-handling) by itself. A custom adapter implements `reconnect()` in place of `_ensure_connection()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **Broker `close()` is called through `domain.brokers.close()`**                | A call to `domain.brokers[name].close()` raises `AttributeError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Call [`domain.brokers.close()`](https://docs.proteanhq.com/dev/reference/adapters/broker/#native-client). A custom adapter still implements `close()`, and the `BrokerPort` default does nothing.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Broker `dlq_inspect()` is now `dlq_get()`**                                  | A call to `dlq_inspect()` on the `Broker` service raises `AttributeError`. The Observatory's OpenAPI operation ID for `GET /api/dlq/{dlq_id}` is now `dlq_get_api_dlq__dlq_id__get`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Rename the call, and the method on a custom broker, to [`dlq_get()`](https://docs.proteanhq.com/dev/reference/adapters/broker/#dead-letter-queues). The arguments do not change. Regenerate an API client built from the Observatory's OpenAPI document.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **Broker `dlq_trim()` takes a cutoff time**                                    | `dlq_trim()` raises `TypeError` for a Redis stream ID and `ValueError` for a naive `datetime`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Pass `older_than` as a timezone-aware `datetime`, such as `datetime(2026, 1, 1, tzinfo=UTC)`. See the [`dlq_trim` reference](https://docs.proteanhq.com/dev/reference/adapters/broker/#dead-letter-queues).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **The inline broker keeps its DLQ on `{stream}:dlq`**                          | On the inline broker, `get_dlq_messages()`, `reprocess_dlq_message()` and `_dead_letter_queue` are gone. `dlq_depth()` counts entries, so a DLQ alert threshold can fire.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Call `dlq_list()` and `dlq_replay()` on the `Broker` service. Read the original message ID from `original_id`, because `dlq_id` is the entry's own ID. See [Dead-letter queues](https://docs.proteanhq.com/dev/reference/adapters/broker/#dead-letter-queues).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **A handler's DLQ overrides take effect**                                      | With `[server.dlq] enabled = true`, the maintenance task uses a handler's `dlq_retention_hours` and `dlq_alert_threshold`, where 0.18 used the `[server.dlq]` values. A shorter retention deletes older entries in the first cycle after the upgrade. With or without `[server.dlq]`, a value that is not a positive integer raises `ConfigurationError` when the engine starts.                                                                                                                                                                                                                                                                                                                                                                                                    | Before you upgrade, check both keys in each handler's `subscription_config`, and in the `[server.subscriptions.<HandlerName>]` section of each event handler, projector and process manager. Write each value as an integer, because a value from an environment variable is a string and raises. Remove a key to keep the `[server.dlq]` value. See [DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **An invalid `[server.dlq]` value raises `ConfigurationError`**                | With `[server.dlq] enabled = true` and an invalid value in the section, the engine raises `ConfigurationError` when it starts. A `dlq` value that is not a table always raises it. An `enabled` value that is not a boolean or an accepted string, such as `0`, `1` or `None`, always raises it too. In 0.18 the engine started, with or without the maintenance task. With a zero or negative `retention_hours`, that task could delete a dead letter queue entry of any age on the Redis broker. In 0.18, an `enabled` value such as `1` or `"enabled"` turned the task on when a configured broker supported dead-letter queues. The values `0`, `None` and `[]` left the task off. `protean eventstore dlq replay` fails with the same error, and the position stays exhausted. | Correct the key that the message names. [DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance) lists the values that raise. To run without a callback, remove `alert_callback`. To keep the 0.18 result of an invalid `enabled` value, replace `1` or `"enabled"` with `true`, and `0`, `None` or `[]` with `false`. To run without the task, set `enabled = false`. Before you start a task that 0.18 left off, check `retention_hours` and each handler's `dlq_retention_hours`. The first maintenance cycle deletes the entries older than the retention of their stream.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **`[server.dlq]` needs a broker with dead-letter queues**                      | With `[server.dlq] enabled = true` and no configured broker that supports dead-letter queues, the engine raises `ConfigurationError` at startup. `protean eventstore dlq replay` and `protean.testing.drain()` fail the same way. 0.18 started without the maintenance task and logged nothing.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Set `enabled = false` under `[server.dlq]` or configure a broker that supports dead-letter queues, such as `inline` or `redis`. See [DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **DLQ depth counts subscriber and backfill DLQs**                              | `protean subscriptions status`, `/readyz`, the Observatory and the `protean_subscription_dlq_depth` metric report higher counts, so an alert on a depth above 0 can start to fire. In 0.18 a subscriber's `dlq_depth` was always `0`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | List the entries with [`protean dlq list`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md). Clear them with `protean dlq replay` or `protean dlq purge`. [How it works](https://docs.proteanhq.com/dev/reference/cli/runtime/subscriptions/#how-it-works) names the DLQ streams that `dlq_depth` counts for each subscription type.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **The Observatory DLQ endpoints reach a subscriber's named broker**            | `/api/dlq` lists, replays and purges the entries on the broker that a subscriber's `broker=` option names, where 0.18 used the `default` broker only. `total_count` can rise. With `?subscription=`, it can fall. The inspect, replay, replay-all and purge endpoints return 500 when a named broker they read fails. When no DLQ stream of the requested subscription is on a broker with dead letter queue support, `GET /api/dlq` returns 501, and replay-all and purge return 503, where 0.18 returned 200 if `default` had support. When only `default` lacks support, a request that covers a stream on a broker with support is served, where 0.18 returned 501 or 503.                                                                                                      | Before you run a script that calls replay-all or purge for a subscriber on another broker, list the entries with `GET /api/dlq?subscription=<stream>&limit=200`. When `total_count` is above 200, read the next pages with `offset`. In a client that reads 501 or 503 as "no DLQ support", expect the status that the [`GET /api/dlq` reference](https://docs.proteanhq.com/dev/reference/server/observability/#dlq-messages-get-apidlq) gives for each case.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **The Observatory trace routes answer an unreachable Redis with 503**          | The Observatory trace routes return 503 when a Redis call raises a `ConnectionError`, where 0.18 returned 500. A `TimeoutError` still gives 500. `GET /stream` sends one `error` event and ends the body.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Check for 503 in a client or health check that read a 500 from a trace route as "Redis is down". See [`GET /api/traces`](https://docs.proteanhq.com/dev/reference/server/observability/#trace-history-get-apitraces) and [`GET /stream`](https://docs.proteanhq.com/dev/reference/server/observability/#sse-stream-get-stream).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **`Caches.get_connection()` raises `ConfigurationError` for an unknown cache** | `domain.caches.get_connection()` and `domain.connection_for()` on a cache-backed projection raise `ConfigurationError` for an unknown cache name.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Catch `ConfigurationError` in place of `AssertionError`. Correct the cache name, or add a `[caches.<name>]` table to the domain configuration. See the [cache interface](https://docs.proteanhq.com/dev/reference/adapters/cache/#interface).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **`get_logger()` events render once**                                          | A `get_logger()` JSON line holds the event's fields at the top level, so a query that parses the `event` field as JSON stops matching. A `caplog` record holds the event dict in `record.msg`. A `dict_config` handler with a plain `logging.Formatter` writes the event dict's `repr`. A `dict_config` handler with a `structlog.stdlib.ProcessorFormatter` leaves out a field that a logging filter writes, such as `trace_id`.                                                                                                                                                                                                                                                                                                                                                   | Read log fields from the top level of the line. In tests, read `record.msg["event"]`. Give a `dict_config` handler a `structlog.stdlib.ProcessorFormatter` with a renderer. Pass `extra_processors=[protean_otel_processor]` to `configure_logging()` to put the trace ids on `get_logger()` lines. [Event dicts in log records](https://docs.proteanhq.com/dev/reference/logging/#event-dicts-in-log-records) gives the change to make for each kind of `QueueHandler`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **`get_logger()` access events are sampled once**                              | With `[logging.sampling]` enabled, more `structlog.get_logger()` events on `protean.access` and the loggers under it reach the logs. 0.18 sampled each of them twice, so a `default_rate` of `0.5` kept a quarter and now keeps half. At a low `default_rate`, 0.18 also dropped most slow events, failed events logged below `ERROR`, and events that match `critical_streams`. An event on which your code sets `sampling_decision`, `sampling_rule` and `sampling_rate` is now always kept, where 0.18 sampled it.                                                                                                                                                                                                                                                               | Lower `default_rate` if the log volume is too high. The setting also applies to Protean's own `protean.access` and `protean.access.http` events. Create and bind your loggers after `domain.configure_logging()` runs, because a logger bound earlier [keeps its old processor chain](https://docs.proteanhq.com/dev/reference/logging/#loggers-created-before-configuration). If your code sets `sampling_decision`, see [which events are kept](https://docs.proteanhq.com/dev/reference/logging/#events-that-carry-sampling_decision). The [sampling rules](https://docs.proteanhq.com/dev/reference/logging/#loggingsampling) apply in order.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **An empty `redact` list masks the default keys**                              | With `redact = []` or `redact = false` under `[logging]`, or `configure_logging(redact=[])`, the values of the [default redact keys](https://docs.proteanhq.com/dev/reference/logging/#default-redact-keys) are logged as `[REDACTED]`. In 0.18 these settings turned redaction off.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Log a value you need to read under a field name that is not a default redact key. To turn redaction off in your own process, call `domain.configure_logging(redact=None)` before `domain.init()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Each `configure_logging()` call sets the access sampling filters**           | A `TailSamplingFilter` that you attached to `protean.access` or `protean.access.http`, or declared in the call's `dict_config`, is gone after a `Domain.configure_logging()` call, or after a `domain.init()` that configures logging. In 0.18 it stayed, and `protean.access` kept the filter of the first call that enabled sampling.                                                                                                                                                                                                                                                                                                                                                                                                                                             | Move the settings of a filter you attached to `[logging.sampling]`, or attach the filter after the last [`Domain.configure_logging()`](https://docs.proteanhq.com/dev/reference/logging/#domainconfigure_logging) call. When several domains share a process, give each one the same `[logging.sampling]` settings, or call `configure_logging()` last on the domain whose settings you want.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Access lines can come from serving processes only**                          | Nothing changes in 0.19 until you set the new `scope` key under [`[logging.access]`](https://docs.proteanhq.com/dev/reference/logging/#loggingaccess). A later release warns when `scope` is unset. A release after that one changes the default from `"always"` to `"server"`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Set `scope = "server"` to adopt the coming default now. Set `scope = "always"` to keep the lines in every process after the default changes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **A query outside a domain context follows the `[logging]` settings**          | A query handler that `domain.dispatch()` runs outside a domain context can log at `WARNING` where 0.18 logged at `INFO`, or the reverse. 0.18 used the built-in defaults of the three slow-handler and slow-query keys in place of the domain's `[logging]` settings.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Check [`slow_handler_threshold_ms` and `slow_query_threshold_ms`](https://docs.proteanhq.com/dev/reference/logging/#logging-config-section) if you alert on slow queries that run outside a domain context.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **A malformed `slow_handler_threshold_ms` counts as 500 ms**                   | With a [`slow_handler_threshold_ms`](https://docs.proteanhq.com/dev/reference/logging/#logging-config-section) that is not a number, such as an empty string from an unset environment variable, a handler run logs its access line as with the default of `500`, and a run over 500 ms logs at `WARNING`. With [`[logging.access] scope = "server"`](https://docs.proteanhq.com/dev/reference/logging/#loggingaccess), a run that succeeds within 500 ms still logs none, unless the engine or `DomainContextMiddleware` started it. In 0.18, a run inside a domain context logged no access line with such a value, unless the run failed.                                                                                                                                        | Set `slow_handler_threshold_ms` to a number, or to `0` to turn off slow-handler lines.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **A slow HTTP request logs `status = "slow"`**                                 | A request is slow when it takes longer than `slow_handler_threshold_ms` (500 ms by default) to start a response with a status below 500. A threshold of `0` turns this off, and no request is slow. Its `access.http_completed` event carries `status = "slow"` in place of a `status` your app bound. With `[logging.sampling]` on, `always_keep_slow` keeps the event. The error rule no longer matches a `status = "failed"` that your app bound on such a request.                                                                                                                                                                                                                                                                                                              | Bind your own value under another name, such as `order_status`. The [`access.http_completed` fields](https://docs.proteanhq.com/dev/reference/logging/#accesshttp_completed) list when Protean sets `status`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **A stream handler needs a stated `[outbox] enabled`**                         | `init()` raises `ConfigurationError` when a handler uses a stream subscription and no setting turns the outbox on or off. In 0.18 the domain initialized. The handler ran under synchronous processing and never ran under asynchronous processing. `enabled = false` also raises when the handler's messages are asynchronous.                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Set `enabled = false` under `[outbox]` to keep running without an outbox when every stream handler's messages are synchronous. `command_processing = "sync"` makes them synchronous for a command handler, and `event_processing = "sync"` for an event handler, projector or process manager. When a stream handler's messages are asynchronous, set `enabled = true` under `[outbox]`, and create the outbox tables with `protean db setup`. On a database under migrations, run `protean db migrate` and `protean db upgrade`. With `enabled = true` and `event_processing = "sync"`, a running server runs each stream event handler, projector and process manager a second time for the same event. To read the event store instead, set `subscription_type = "event_store"` on the handler. When the handler's `subscription_config` holds `subscription_type`, change it there, because it overrides the option. For a command handler, set the type on the first handler registered for its stream category. The type has no effect on a process manager with `sequential_by` when the default broker partitions streams, as the `redis` broker does. Such a process manager always reads streams. The [`outbox` reference](https://docs.proteanhq.com/dev/reference/configuration/#outbox) lists what each value does. |
| **An outbox that nothing reads raises `ConfigurationError`**                   | `init()` raises when the outbox is on, `default_subscription_type` is not `"stream"`, no handler uses a stream subscription and `external_brokers` lists no configured broker. In 0.18 `enable_outbox = true` with an `event_store` default always raised. That combination now works when a handler uses a stream subscription or `external_brokers` names a broker.                                                                                                                                                                                                                                                                                                                                                                                                               | Set `enabled = false` under `[outbox]` and delete `enable_outbox`. To keep the outbox, set `subscription_type = "stream"` on a handler or name a broker in `external_brokers`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **An unknown subscription profile raises at `init()`**                         | `init()` raises `ConfigurationError` when a handler takes an unknown profile from its own options, from its section under `[server.subscriptions]` or from `default_subscription_profile`. In a domain with a handler, it also raises when `[server.subscriptions]` or a handler's section in it is not a table, and when `[server.profiles]` is invalid, such as a custom profile with an unknown field. A section that matches no handler passes. In 0.18 `init()` passed, and the server failed at startup when a subscription used the invalid setting.                                                                                                                                                                                                                         | Correct the setting that the error names. For an unknown profile, the error lists the valid profiles.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **`[outbox] enabled` turns the outbox on**                                     | `enabled` under `[outbox]` turns the outbox on or off. `enable_outbox = true` and `default_subscription_type = "stream"` still turn it on while `enabled` is unset. Each emits `RemovedInProtean021Warning`, and 0.21.0 removes both switches. While `enabled` is unset, `init()` raises `ConfigurationError` when `enable_outbox` is a string that spells no boolean, such as `"maybe"`. In 0.18 a domain with a `"stream"` default ignored that string and kept the outbox on.                                                                                                                                                                                                                                                                                                    | Set `enabled = true` under `[outbox]`. Delete `enable_outbox`. Keep `default_subscription_type`, which still selects the subscription type.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **`process()` refuses an async command that cannot reach its handler**         | `domain.process()` raises `ConfigurationError` for an asynchronous command when a stream subscription reads its stream category and the outbox is off. The first command handler registered for the category chooses the subscription. When the calling process has no command handler for the category, its server configuration chooses the subscription. Protean does not store the command. The error also covers `asynchronous=True` in a domain with `command_processing = "sync"`, where 0.18 ran the handler in the calling process.                                                                                                                                                                                                                                        | Set `enabled = true` under `[outbox]`, or submit the command with `asynchronous=False` when its handler is registered in the calling process. To keep the outbox off and run the command after the caller's commit, set `subscription_type = "event_store"` where the error says.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **`[server.dlq] enabled = "false"` as a string turns the task off**            | The strings `"false"`, `"0"`, `"no"` and `"off"` turn the DLQ maintenance task off, in any letter case and with or without surrounding whitespace. A string of only whitespace turns it off too. In 0.18 each of these strings turned the task on when a configured broker supported dead-letter queues. On the `redis` broker, that task deleted the entries older than their retention and raised the depth alert. After the upgrade, those entries stay in the dead letter queues and the depth alert stops.                                                                                                                                                                                                                                                                     | To keep the task, set `enabled = true`. When the value comes from an environment variable, set the variable to `true`. See [DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **The structlog processors return a `MutableMapping`**                         | mypy and pyright report an error on code that uses the result of `protean_correlation_processor()`, `protean_otel_processor()` or `protean_redaction_processor()` as a `dict[str, Any]`, such as an assignment, a return value, an argument or a call to `.copy()`. The mypy codes include `[assignment]`, `[return-value]`, `[arg-type]` and `[attr-defined]`. The pyright rules include `reportAssignmentType`, `reportReturnType`, `reportArgumentType` and `reportAttributeAccessIssue`. Both also report an error on code that types the result of `make_redaction_processor()` as a callable that returns a `dict[str, Any]`.                                                                                                                                                 | Annotate the event dict as `MutableMapping[str, Any]`, from `collections.abc`, in the code that calls or wraps a processor. Where the code needs a `dict`, such as for `.copy()`, pass the result to `dict()`. [`Domain.configure_logging`](https://docs.proteanhq.com/dev/reference/logging/#domainconfigure_logging) gives the processors' type.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |

### Testing

| What changed                                                    | Error or symptom                                                                                                                                                                                                                                                                | Fix                                                                                                                                                                                                                                                                                                        |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **`--protean-env` wins over `PROTEAN_ENV`**                     | `pytest --protean-env memory` applies the `[memory]` overlay when the shell already sets `PROTEAN_ENV`. In 0.18 the shell's value applied.                                                                                                                                      | To select the environment from the shell, remove `--protean-env` from `addopts`, `PYTEST_ADDOPTS` and the pytest command. The [pytest plugin reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/#cli-options) gives the order of precedence.                                        |
| **A domain imported in `conftest.py` applies the test overlay** | When the shell sets no `PROTEAN_ENV`, a domain that `conftest.py` imports at module level applies the `[test]` overlay, or the one `--protean-env` names, where 0.18 used the base configuration. `os.environ.setdefault("PROTEAN_ENV", ...)` in a `conftest.py` has no effect. | Check that the `[test]` overlay names the adapters the tests need. In `conftest.py`, assign `os.environ["PROTEAN_ENV"]` before the domain import, or set `addopts = --protean-env=<name>`. See the [pytest plugin reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/#cli-options). |
| **A domain with no config file emits no `UserWarning`**         | A test that wraps the creation of such a domain in `pytest.warns(UserWarning)` fails.                                                                                                                                                                                           | Remove the assertion, or check for the `DEBUG` record that `domain.init()` writes. See [the configuration reference](https://docs.proteanhq.com/dev/reference/configuration/#configuration-files).                                                                                                         |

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

IR v0.5.0 changes the [`kind`](https://docs.proteanhq.com/dev/reference/ir-specification/#field-kinds), `type` or other attributes of these fields. Each `Customer` field below shows one kind of change.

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
| `address_book: dict[str, Address] = field(default_factory=dict)`                     | kind `dict`, type `Dict`               | kind `value_object_dict`, `target` and `content_type` `Address` |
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

`protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function from each element to its [database models](https://docs.proteanhq.com/dev/reference/cli/upgrade/#database-models). The tables and columns keep their names. The examples use PostgreSQL.

The command drops the `referenced_as` of a value object that no aggregate, entity or projection holds in a field of its own. It looks for the holders under the [project root](https://docs.proteanhq.com/dev/reference/cli/upgrade/#where-each-class-gets-its-domain). When no `pyproject.toml` exists at or above `<path>`, pass the folder that holds every module of the project.

[`referenced_as` is removed](#referenced_as-is-removed) shows the new form of a stored name.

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

______________________________________________________________________

## `referenced_as` is removed

No field takes `referenced_as`. `field()`, `auto()` and `timestamp()` raise `TypeError` for the keyword. A stored name goes on the element's [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

`HasMany`, `HasOne` and a `ValueObject(...)` field took no stored name from the keyword in 0.18. Deleting it there changes no stored name. [Value objects and links](#stored-names-of-value-objects-and-links) shows how to rename an attribute of a value object and a link.

Deleting the keyword alone changes the stored name

In the example below, Protean then reads and writes the column `name`, and the saved values stay in `full_name`. Add the rename to a database model in the same change.

`protean upgrade <path>` moves the `referenced_as` of a field function to the database models. Run it, then [check the result](#check-the-result).

On PostgreSQL, MySQL, SQL Server and SQLite, the rename is a column:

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

On the memory and Elasticsearch adapters, the rename is a string:

```
# fragment
class CustomerElasticsearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
):
    name = "full_name"
```

### Value objects and links

- **An attribute of a value object** is stored as [`<field>_<attribute>`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form) in each element that embeds the value object. In 0.18, a save stored no value for an attribute that set `referenced_as`, and two fields of one value object shared its column. Each field now has its own column. To name that column, rename it on the model of each element, as in `home_city = sa.Column("town")`.
- **A `Reference` to another aggregate** becomes a plain field when you run `protean upgrade`. The field takes the stored name of the link, such as `parent_ref`, so the column keeps its name.
- **A link to an identifier that set `referenced_as`** took the stored name of the identifier. With `code = String(identifier=True, referenced_as="ref")` on `Basket`, the link `basket_ref` becomes `basket_code`. To keep the column, rename the link, as in `basket_code = sa.Column("basket_ref")`.
- **The link of a child** takes the [name in `via`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#customizing-foreign-keys-with-via), as in `items: list["Item"] = field(via="basket_ref", default_factory=list)`.

### Query and index names

Queries and indexes take the domain name, whatever the stored name is. Change each name that a query or an index used in 0.18:

| Declaration in the 0.18 code                                                                                                    | Name in 0.18            | Name in 0.19        |
| ------------------------------------------------------------------------------------------------------------------------------- | ----------------------- | ------------------- |
| A field `reference` with `referenced_as="ref"`                                                                                  | `reference` or `ref`    | `reference`         |
| A `Reference` field `order` with `referenced_as="parent_ref"`, which `protean upgrade` replaces with a plain field `parent_ref` | `order` or `parent_ref` | `parent_ref`        |
| An attribute `city` of the value object field `destination`, with `referenced_as="town"`                                        | `town`                  | `destination__city` |

A [`Record` from `only()`](#queries-and-indexes-take-domain-names) holds the value under the field name. In 0.18, the field came back under its stored name, such as `ref`.

These declarations change the default name of the index. `Index("parent_ref")` and its default name stay the same, because the plain field is named `parent_ref`.

| Index in 0.18   | Index in 0.19                | Default name in 0.18 | Default name in 0.19           |
| --------------- | ---------------------------- | -------------------- | ------------------------------ |
| `Index("ref")`  | `Index("reference")`         | `ix_shipment_ref`    | `ix_shipment_reference`        |
| `Index("town")` | `Index("destination__city")` | `ix_shipment_town`   | `ix_shipment_destination_city` |

To keep the existing index, pass its name, as in `Index("reference", name="ix_shipment_ref")`.

______________________________________________________________________

## Outbox claim order

The outbox processor used to claim rows by priority alone. Rows of the same priority came back in whatever order the database returned them, so on PostgreSQL one aggregate's events could be published out of commit order.

`claim_batch` and `find_unprocessed` now order rows by:

1. `priority`, highest first.
1. `created_at`, oldest first.
1. `sequence_number`, lowest first.
1. `id`, lowest first.

The Unit of Work now writes [`sequence_number`](https://docs.proteanhq.com/dev/reference/guarantees/#outbox-ordering) on every outbox row. It holds the event's position within its commit.

### When can the claim order differ from commit order?

One aggregate's events go out in commit order. Rows of different aggregates go out in the order their rows were built. [Outbox ordering](https://docs.proteanhq.com/dev/reference/guarantees/#outbox-ordering) lists each case where the claim order differs from commit order.

A SQL Server outbox table created before 0.19 rounds `created_at` to about 3 milliseconds, so the rows of two commits can interleave. To prevent this, convert the column as [SQL Server stores a `datetime` as `DATETIME2`](#sql-server-stores-datetime-as-datetime2) describes.

### Rows written before the upgrade

Rows already in the outbox have a NULL `sequence_number`. Among rows with the same `created_at`, they sort after the rows that have a number.

On the SQL databases and the in-memory adapter, a repository query that orders by a nullable field now [places NULLs by one rule](https://docs.proteanhq.com/dev/reference/adapters/database/#sort-order-of-empty-fields). PostgreSQL and the in-memory adapter already followed it. If a query relied on NULLs coming first in an ascending sort on SQLite, MySQL, MariaDB or SQL Server, the query now gets them last.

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

The claim now [holds a row until the earlier rows of its key](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-outbox-keeps-a-key-in-order) in the same target
broker, stream category and priority lane have been published or discarded, or are
claimed in the same call. Rows without a partition key are claimed as before.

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

An [`abandoned` row now stops its key](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-outbox-keeps-a-key-in-order): none of the key's later rows publish until you
retry or skip that row.

The cleanup job no longer deletes abandoned rows that have a partition key,
since deleting one would let the key's later rows publish out of order.

To restart a halted key, either retry the abandoned row or skip it.
[`protean outbox halted`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-halted) lists the halted keys
with the id of each one's abandoned row.
[Retrying](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-retry) sends the row again:

```

protean outbox retry <row id> --domain=my_domain

```

[Skipping](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-discard) the row marks it `discarded` without
sending it:

```

protean outbox discard <row id> --reason "payload rejected by the broker" --domain=my_domain

```

Two outbox methods changed with these commands:

- `Outbox.reset_for_retry()` now also sets `retry_count` back to 0, so a
  retried row gets the full number of attempts again. Code that called it and
  expected the count to carry over now sees 0. A row whose `max_retries` is 0
  gets `max_retries` 1, since the processor never claims a row with no
  attempts left.
- `OutboxRepository.cleanup_old_messages()` now also deletes discarded rows
  older than `abandoned_retention_hours`, and its result has a `discarded`
  count. `total` includes that count.

Do not delete an abandoned row to restart its key.
[Outbox reconciliation](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) can rebuild the row, and
the rebuilt row then publishes after the key's later rows.

---

## Event-sourced commits on an own-connection event store

The memory and Message DB event stores, and a SQL event store with its own
`database_uri`, [commit each append on their own connection](https://docs.proteanhq.com/dev/reference/guarantees/#event-store-exceptions).
Before, a failure after the append raised `TransactionError`, and the events
stayed in the stream. A retry of the command then applied it a second time.

Two things change for a Unit of Work that appends an event-sourced
aggregate's events to such a store:

1. A failure in a before-commit hook, the outbox save or the database commit
   [no longer fails the commit](https://docs.proteanhq.com/dev/reference/guarantees/#event-store-exceptions). The outbox sweep at
   server startup rebuilds the lost outbox rows for the `default` provider only. For
   another provider, run `protean outbox reconcile --provider=<name>`.
2. The commit raises `IncorrectUsageError` before it appends the aggregate's
   events when any other database write ran in the same Unit of Work. Such writes include a
   state-based aggregate, a projection and the processed-message marker of an
   `idempotent=True` handler:

```

IncorrectUsageError: Event-sourced aggregate `Order` cannot commit in the same Unit of Work as other database writes: aggregate `Inventory`. The event store commits its append on its own connection, so a failed database commit would keep the events and lose these writes. Commit each change in its own Unit of Work, and connect them with domain events.

```

A SQL event store that
[shares the `default` provider](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#sharing-the-default-database)
keeps the earlier behaviour on both points.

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

`protean check` reports some of these cases as
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write),
an error that fails the check. It does not report an idempotent projector.

---

## The processed-message marker stores unsent messages

The marker of a subscriber or projector with `idempotent=True` now also
[stores the broker messages that it published](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect), so
a redelivery sends the messages of a failed send. Before, the next delivery skipped the
subscriber or projector and the messages were lost.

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

---

## The outbox and the processed-message marker store a text `id`

The `id` of `Outbox` and `ProcessedMessage` is now
[a `str` in a `VARCHAR(36)` column](https://docs.proteanhq.com/dev/reference/adapters/database/#read-the-tables-a-sql-provider-owns)
on every `identity_type`. Before, the column followed the domain's `identity_type`, and
the `identity_strategy` generated the value.

`Outbox.target_broker` no longer replaces a NULL with the default broker name.
Loading a row with a NULL `target_broker` raises `ValidationError`. The effect on
the server depends on [`outbox.external_brokers`](https://docs.proteanhq.com/dev/reference/configuration/#outbox):

- **Not set:** One row with a NULL `target_broker` stops the whole batch, and the
  server publishes none of its rows.
- **Set:** The server never publishes a row with a NULL `target_broker`, and the
  other rows still publish.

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

Run it before you start 0.19. The
[sweep at startup](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#automatic-startup-sweep) does not count a row
with a NULL `target_broker`, so the server adds a second row and publishes the event
again. The `UPDATE` then fails on the unique index over `message_id` and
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

## SQL Server stores a `datetime` as `DATETIME2`

On SQL Server, a `datetime` field used to map to a `DATETIME` column, which rounds to
about 3 milliseconds. It now
[maps to `DATETIME2`](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#date-and-time-columns). Other
databases are unchanged.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get
  `DATETIME2` columns.
- **Existing deployments**: Protean does not change an existing table, so its
  columns stay `DATETIME` and keep rounding. Convert them.

Convert the outbox's `created_at`, because a rounded value can
[change the order in which events are published](#when-can-the-claim-order-differ-from-commit-order).

### Convert a column

```

ALTER TABLE <table> ALTER COLUMN <column> DATETIME2 NULL;

```

Write `NULL` for an optional field and `NOT NULL` for a required one.
`ALTER COLUMN` sets the column's nullability to what the statement says, and
makes it nullable when the statement says nothing.

SQL Server refuses to alter a column that an index or a constraint uses. Drop
an index with `DROP INDEX <index> ON <table>` and create it again after the
`ALTER`. A `datetime` field with `unique=True` has a `UNIQUE` constraint with a name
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

The `processed_at` column of the `processed_message` table also stays `DATETIME`. Convert it the same way, with
`ALTER TABLE processed_message ALTER COLUMN processed_at DATETIME2 NULL`. Until
then, the cutoff for removing old records can be off by up to 3 ms.

---

## Elasticsearch maps long string fields to `text`

Elasticsearch refuses a `keyword` value over 32766 bytes. Protean used to map
every string field to `keyword`, so a save of a long `str` value failed.

Protean now maps a `str` field with no `max_length`, or a `max_length` over
8191, to [`text` with a `wildcard` sub-field named `keyword`](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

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

---

## Elasticsearch maps a field with `choices` by its values' type

The Elasticsearch adapter used to map every field with `choices` to `keyword`.
It now maps the field by
[the type its values share](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping), such as
`integer` for `level: int = field(choices=[1, 2])`. A field with `str` choices keeps
`keyword`.

### Who is affected

New indexes need nothing.

- **An Elasticsearch index with an `int`, `float`, `bool`, `date`,
  `datetime` or `timedelta` field that has `choices`**: The index keeps the `keyword`
  mapping it was created with. Elasticsearch cannot change a field's type in
  place. Drop and recreate the index, then reindex the data, to get the new
  mapping.

---

## Elasticsearch stores a `Decimal` as exact text

The Elasticsearch adapter used to store a `Decimal` as a JSON number, which
kept about 16 significant digits. It now stores the exact value as text, in a
field, a list, a set and a dict. `Decimal("1.10")` is stored as `1.1`, and loads as
`Decimal("1.1")`. [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) states
the form of the text, and how a filter and `update_all()` read a `str`.

### Who is affected

- **Existing documents with a `Decimal` value**: They hold JSON numbers. They
  load without an error, but some filters miss them. `amount=Decimal("2")` looks
  for `2`, and the old document holds `2.0`. Save these documents again.
- **Existing documents with a `Decimal` identifier, and documents that link to
  them**: Protean 0.19 [refuses a `Decimal` identifier declared with
  `field()`](#an-identifier-declared-with-field-follows-the-identifier-rules)
  when Python creates the class. The documents hold the identifier and the link
  as a number such as `2.0`.
  [Change the identifier to `str`](#change-a-decimal-identifier-to-str).
- **Code that prints a loaded value**: Format the value with a fixed number of
  places, such as `f"{invoice.amount:.2f}"`.
- **Code that reads `only()` results**: A `Decimal` field in a `Record` is now a
  `Decimal`. It was the stored value, such as a `float`.
- **Fields annotated `list[Any]` that hold a `Decimal`**: The field now
  [refuses a `Decimal`](#free-form-json-annotations-accept-only-json-content) with
  `ValidationError`. Declare `list[Decimal]` to store one.
- **`dict[str, Any]` fields that hold a `Decimal`**: The field now
  [refuses a `Decimal`](#dict-fields-accept-only-json-content) with
  `ValidationError`. Declare `dict[str, Decimal]` to store one.
- **Code outside Protean that reads the index**: It receives text where it
  received a number.
- **Fields with a `converter` whose class has a `to_dict()` or a `model_dump()` that returns a
  `Decimal`**: The document holds that `Decimal` as text, so the field's validator
  receives a `str` where it received a number. Make the validator accept both. A
  `Decimal` field of a Pydantic model accepts both by default.
- **Custom models that map a `Decimal` field to `Integer()` or `Long()`**:
  Elasticsearch refuses the text of a value with a fraction, such as `1.5`, and
  the save raises `DatabaseError`. Map the field to `Double()` or `Keyword()`,
  and recreate the index.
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
has a `Decimal` value. The next section covers an aggregate whose identifier was
a `Decimal`.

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

### Change a `Decimal` identifier to `str`

The examples change `ExchangeRate`, whose identifier is `value`. 0.18 used the
text of the identifier as the document id, such as `1.10` for `Decimal("1.10")`.
That text becomes the new identifier, so each document keeps its id. Back up the
index first.

1. Annotate the identifier `str`, and pass the text wherever your code passed a
   `Decimal`, as in `get("1.10")`:

```

# fragment

class ExchangeRate(Aggregate): value: str = field(identifier=True, max_length=50) label: str | None = None

```
2. Write the text into the link of each document that points to an
`ExchangeRate`. This example has the child index `rate_tier`:

```

# fragment

from collections import defaultdict

from elasticsearch.helpers import scan

from protean import current_domain

client = current_domain.databases["default"].get_connection() index = "exchange_rate" # With NAMESPACE_PREFIX = "prod": "prod_exchange_rate"

identifiers = defaultdict(list) for document in scan(client, index=index): identifiers\[document["\_source"]["value"]\].append(document["\_id"])

links = { child\["\_id"\]: child["\_source"]["exchange_rate_value"] for child in scan(client, index="rate_tier") } ambiguous = { child_id: identifiers[link] for child_id, link in links.items() if len(identifiers[link]) > 1 } if ambiguous: raise ValueError(f"Set the link of these children by hand: {ambiguous}")

for child_id, link in links.items(): if identifiers\[link\]: client.update( index="rate_tier", id=child_id, doc={"exchange_rate_value": identifiers[link][0]}, refresh=True, )

```

The old link kept about 16 significant digits, and `1.1` and `1.10` had the
same link. When a child's link fits more than one identifier, the code raises
`ValueError` before it changes any document. The error lists each such child
with the identifiers its link fits. Write the text of the right one, such as
`"1.10"`, into the child's `exchange_rate_value`, and run the code again.
3. Write the text into each `ExchangeRate` document:

```

# fragment

for document in scan(client, index=index): client.update( index=index, id=document["\_id"], doc={"value": document["\_id"]}, refresh=True, )

```
4. When the aggregate or a child entity has a `Decimal` value of its own,
[save the documents again](#save-existing-documents-again). For a child, load
each aggregate, assign the child's field to itself, and add the aggregate.

See [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).

---

## A database model's `schema_name` names its table

A database model can set `schema_name`, as in
`class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers")`. The
SQL providers already stored rows in that table. Protean now reads the
model's `schema_name` in every other place that names the table.

- **[Memory provider](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#overview)**: Rows are kept under
`crm_customers`, where they were kept under `customer`.
- **`has_table()`**: Looks for `crm_customers` on the SQL providers.
- **[`protean schema render --indexes`](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-render)**: The
statements, the default index names and the output file name `crm_customers`.
- **Elasticsearch**: The refresh after `delete_all()` and `delete_top()`
targets the index the delete used. A model that subclasses `ElasticsearchModel` and
declares no inner `Index` used to read and write with no index name. It now
[takes one from its `schema_name`](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#namespace-prefixing).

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
| A `str` with `max_length=n` | `VARCHAR(n)` |
| `auto()` annotated `str` with no `max_length`, on the `uuid` strategy | `VARCHAR(36)` |
| An `int` | `INTEGER` |
| A `uuid.UUID` | UUID |

[Enum and UUID fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#enum-and-uuid-fields) gives the type
of a UUID column on each database.

The implicit `id` field, and an `auto()` field annotated with the type of the
domain's `identity_type`, keep the
[column type of that `identity_type`](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types). On a
`string` domain, the length of that column now depends on the field:

| Identifier on a `string` domain | Column now |
| --- | --- |
| `auto()` with `max_length=n` | `VARCHAR(n)` |
| The implicit `id`, on the `uuid` strategy | `VARCHAR(36)` |
| `auto()` with no `max_length`, on the `uuid` strategy | `VARCHAR(36)` |

On the `function` strategy, follow
[A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length).

A column that links to an entity, such as a child's `<parent>_id` column, now takes
[the type of the identifier it points to](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types).

### Who is affected

New tables need nothing. An existing table needs a conversion when its
identifier column or a link column changes type. The domain's `identity_type`
gave the old column: `VARCHAR(255)` on `string`, `INTEGER` on `integer` and
UUID on `uuid`. Compare it with the column the table above gives. For an
identifier that had `increment=True`, follow
[`Auto(increment=True)` is removed](#autoincrementtrue-is-removed).

- **An `int` identifier on a `string` domain**: PostgreSQL refuses to
compare a `VARCHAR` column with an integer, so a lookup fails until you
convert the column. MySQL, MariaDB and SQLite convert the value in a
lookup. Until you convert the column, they still sort and compare its
values as text.
- **A `str` identifier on a `uuid` domain**: The column held only
UUID-shaped strings. Convert the column and rewrite its values in the form
Protean returned on load: lowercase hex digits in groups of 8, 4, 4, 4 and
12, joined with `-`.
- **A `str` identifier on an `integer` domain**: The column held only
numeric strings. Convert it to `VARCHAR(n)`, where `n` is the field's
`max_length`.
- **An `int` identifier on a `uuid` domain**: Saves failed before, so the
table holds no rows. Drop it and let Protean create it again.
- **Any other identifier whose column changes type**: Convert the column to
the type in the table above, the same way as `invoice` below.
- **A link to a converted identifier**: Convert the link column to the same
base type as the identifier.

An `INTEGER` column holds
[values up to 2147483647](https://docs.proteanhq.com/dev/reference/configuration/#identity_type). When the stored values of
an `int` identifier exceed it, the conversion fails. Declare that column
as `BIGINT` in a custom database model, and convert the column to `BIGINT`.

An identifier declared as `number: Decimal = field(identifier=True)`
[raises `IncorrectUsageError`](#an-identifier-declared-with-field-follows-the-identifier-rules)
on every database. Annotate it `str`, and convert its column and each link column
to `VARCHAR`, the same way as `book` below.

### Convert the columns

In these examples, `book` has a `str` identifier `isbn` on a `uuid` domain,
and `invoice` has an `int` identifier `number` on a `string` domain.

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

SQLite cannot change a column's type. For the `str` identifier, rewrite the
values:

```

UPDATE book SET isbn = lower( substr(isbn, 1, 8) || '-' || substr(isbn, 9, 4) || '-' || substr(isbn, 13, 4) || '-' || substr(isbn, 17, 4) || '-' || substr(isbn, 21, 12));

```

For the `int` identifier, rebuild `invoice`, so its values sort as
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

No database assigns a field's value. Importing `Auto` from `protean.fields` raises
`ImportError`. `auto()` raises `TypeError` for `increment`.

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

`_create_new()`
[calls `next_invoice_number` only for the identifier](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#declarations-that-generate-a-value).
In the factory method of an event-sourced aggregate, call the function yourself and put
the number in the creation event. Set the field from the event in the `@apply` handler.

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

1. On an event, remove `@computed_field` and keep `@property`, because an event
   [refuses `@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields). Keep `@property` also on a value object that an event holds.
2. On any other element, use `@property` when no code needs the value in
   `to_dict()`, in a message or in the database. 0.18 left the value out of
   those three too.
3. Otherwise, use `@computed`, and annotate the return type. `to_dict()` and
   message payloads now include the value.
4. On a SQL database, add the new column with a migration. The column is empty in
   the rows saved earlier, so a query on it misses them
   [until a save writes the row](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields). To fill the column, compute the value in SQL in the migration, or
   load each aggregate, assign a field to itself and save the aggregate. For the
   column of a child entity, assign a field of each child to itself, because a save
   [writes only the children that changed](https://docs.proteanhq.com/dev/reference/fields/association-fields/#saving-child-entities). Pick a plain
   `str` or number field that has neither `frozen=True` nor `transitions`.
5. Replace each `model_dump()` or `model_dump_json()` call that reads the value.
   In 0.18, both included a `@computed_field`. In 0.19, both
   [leave out a `@computed` value](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) and a
   `@property` value. `to_dict()` includes a `@computed` value.

See [Computed fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) for the rules
on the method.

---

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

[The length rule](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style) lists the elements and
the fields that it skips. When a plain mixin annotates a `str` field that an `Index`
lists, declare the field on the element with `field(max_length=...)`.

On the `function` strategy, set `N` to the longest value your identity function
returns, and pass the function as `default_factory`:

```

# fragment

from uuid import uuid4

def next_customer_id() -> str: return f"CUS-{uuid4().hex[:12]}"

class Customer(Aggregate): id: str = field(identifier=True, max_length=16, default_factory=next_customer_id)

```

### An identifier stored as UUID text holds 36 characters

Protean now stores a UUID it generates as text in 36 characters. On the `uuid`
strategy, a longer value for
[such an identifier](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types) with no
`max_length` raises `ValidationError`. A stored value that is longer still loads. When a
stored event gives a projection a longer identifier, a rebuild skips the event, and the
rebuilt projection lacks the changes from that event.

When your code passes longer values, declare the identifier with a
`max_length`:

```

# fragment

class Customer(Aggregate): id: str = field(identifier=True, max_length=40, default_factory=next_customer_id)

```

The IR records `max_length: 36` on each identifier Protean sizes to 36, and
`protean ir check` reports a committed `.protean/ir.json` as stale. Regenerate
it with the command in the [upgrade checklist](#upgrade-checklist).

### Identifier columns take the identifier's length

A new table stores a generated UUID identity held as text in
[`VARCHAR(36)`](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types), and a string identifier
with `max_length` in a column of that length. A link column on MySQL and MariaDB takes
the length of the string identifier it points to.

[MySQL and MariaDB](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#string-columns-used-as-keys) and
[SQL Server](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#string-columns-used-as-keys) limit the
length of a key column. Choose a `max_length` within the limit of your database.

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
| `precision` or `scale` on a collection of `Decimal`, such as `list[Decimal]` with `field(precision=19)` | The same as the row above |
| A `Decimal` with neither, in a column of its own | When Protean builds the table's model on MySQL, MariaDB or SQL Server, unless a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the column's type |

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

A union of `Decimal` and another type, such as `Decimal | int`, raises with or without
the two numbers. Annotate the field with one of the
[legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types).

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

[`Decimal`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) lists the fields that need neither number.

### Choose the two numbers

`NUMERIC(19, 0)` holds 19 digits before the point, and `NUMERIC(19, 4)` holds 15.
Choose a `precision` that leaves room for the longest whole part you store.

Protean [checks both numbers](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) when it loads a stored
event. On an event, choose numbers that cover the events already stored.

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
with other last digits. A new table now [stores the exact value as text](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#decimals).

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
  `endswith`**: These lookups [search the stored text](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#decimals). A `NUMERIC` column holds a
  saved `10.50` as `10.5`, and a text column holds `10.50`. When you save `10.50`
  to a text column, `total__iexact="10.5"` and `total__endswith=".5"` do not find
  the row. A converted row holds `10.5`, and both find it. To find a number, use
  `total=Decimal("10.5")`.
- **Raw SQL that reads a `Decimal` column**: On a text column, a query returns
  text such as `"10.50"`. `total < 100` compares numbers, and a function result such as
  `coalesce(total, 0)` [does not](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#decimals). Name the collation to compare the result as a
  number:
  `coalesce(total, '0') COLLATE protean_decimal < '100'`.
- **Tools outside Protean that open the database**: They can read the column, and
  [some other statements fail](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#other-tools).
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

A free-form list is a list field that declares no item type: `list[Any]` or
`list[dict[str, Any]]`, with or without `| None`. The
PostgreSQL adapter used to store it in a `VARCHAR[]` or `TEXT[]` column. The
column turned every item into text, so `[1, 2]` read back as `['1', '2']` and
`[True]` as `['true']`. A list that mixed types, or held dicts, failed at
save. The adapter now stores a free-form list in a
[`JSON` column](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#capabilities), and
[each item loads with its own type](https://docs.proteanhq.com/dev/reference/fields/container-fields/#items-with-no-type).
A list that declares its item type, such as `list[str]`, keeps its `ARRAY` column.

The `any`, `overlap` and `contains` lookups now
[raise `NotImplementedError` on a free-form list](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#list-lookups),
on every adapter. Before, each adapter compared the items in its own way. SQLite raised
`AttributeError` for `any` and `overlap`, and ran `contains` as a substring match on the
stored text.

On PostgreSQL, `exact` with a collection, `in`, a comparison lookup such as `gt`, a text
lookup, a sort and an `Index` on a free-form list
[fail on the `JSON` column](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#lists-with-no-item-type).
`isnull`, and `exact` with `None`, work on it.
On every database, [a list field cannot be unique](#a-list-or-set-field-cannot-be-unique).

A list field with a default, set to `None`, is now saved as
[SQL `NULL`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#none-in-a-json-list) in a JSON column. SQLite,
MySQL and MariaDB keep each list field in a JSON column, `list[str] | None = None`
included. On these three databases, a row saved earlier holds the JSON value `null` instead, and `isnull=True` does
not find it.

### Who is affected

- **A PostgreSQL table with a free-form list column**: The table keeps its
array column until you convert it. Protean still reads the column, and a
save raises `TransactionError` caused by a `DatatypeMismatch` error.
- **A filter with `any`, `overlap` or `contains` on a free-form list**: The
filter raises `NotImplementedError` on every adapter.
- **A sort on a free-form list on PostgreSQL, or a filter on one other than `isnull` and
`exact` with `None`**: The call raises `NotImplementedError` or a database error.
- **A free-form list in an `Index` on PostgreSQL**: Creating the table fails, and
so does converting the column.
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
the one that `unique=True` created in 0.18, before you convert it.

When a filter uses `any`, `overlap` or `contains` on the field, or the field
needs an `Index`, declare the item type the list holds, such as `list[str]`. The
field then keeps its `ARRAY` column on PostgreSQL, and needs no conversion.

On SQLite, MySQL and MariaDB, set the column of each list field that has a
default to SQL `NULL` in each row that holds the JSON value `null`, so that `isnull=True` finds the row.

---

## Enum and UUID fields store their values in typed columns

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

An item type gets `choices` from a
[shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types), as in
`list[Size]` with `type Size = Annotated[int, field(choices=[2, 10])]`.
[Enum and UUID fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#enum-and-uuid-fields) gives the UUID
column of each database.

The Elasticsearch adapter used to map an Enum field with `int` values to `keyword`. It now
[maps the field to `integer`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#enum-and-uuid-fields).

A text lookup (`iexact`, `contains`, `icontains`, `startswith` or `endswith`) on a
`uuid.UUID` field that is not an identifier now
[raises `NotImplementedError`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#enum-and-uuid-fields). Filter the
field with `exact` or `in`.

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
  values, the column stays `VARCHAR[]` and needs no conversion.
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
  that is also a subclass of `int`, such as an `IntEnum`, loads.
- **Value object items**: The item fails to load.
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

An identifier declared as `digest: bytes = field(identifier=True)`
[raises `IncorrectUsageError`](#an-identifier-declared-with-field-follows-the-identifier-rules)
on every database when Python creates the class.

The change also covers a `bytes` field with `choices` and a `bytes` field of an embedded
value object. [Column type of a `bytes` field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#column-type-of-a-bytes-field)
states how a list, set or dict stores `bytes`, and which databases refuse the new column as
a key.

### Who is affected

- **A table with a `bytes` field on PostgreSQL, MySQL, MariaDB or SQL Server**:
Convert the column before you deploy.
- **A table with a `bytes` field on SQLite**: No statement is needed. The old
column already holds the bytes, and the field loads and filters as before.
`protean db check` reports the column as changed.
- **A `bytes` identifier on any database**: Use a `str` identifier with a
`max_length`, or a generated identifier.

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

## Convert the column of a field typed by a `type` statement

In 0.18, the SQL adapter gave an unlimited text column to a field whose type is a
`type` statement, such as `starts_at: Moment | None` with
`type Moment = datetime`. The field now gets the column of the statement's value.
The change covers a field that an element class declares, with the `type`
statement before or after the class, and the fields of an embedded value object.
A plain mixin's field with a `type` statement and no `field()`
[raises an error](#a-field-typed-by-a-type-statement-gets-a-typed-column).

### Who is affected

New tables and new indexes need nothing. An existing table keeps its text column,
and an existing Elasticsearch index keeps the `keyword` mapping of the field.
A `type` statement whose value is `str` or an Enum with `str` values needs
nothing. For each other value, convert the column with the steps that this table
names:

| Value of the `type` statement | Steps |
| --- | --- |
| `datetime`, `date`, `int`, `float`, `bool`, `Decimal`, `list[T]`, `dict[str, T]` | [Convert the columns](#convert-the-columns-of-shared-types) |
| A value object | [A value object](#convert-a-value-object-shared-type) |
| `time`, `timedelta`, `set[T]` | [Time, timedelta and set fields](#time-timedelta-and-set-fields-get-columns-of-their-own-type) |
| `uuid.UUID`, an Enum with `int` values | [Enum and UUID fields](#enum-and-uuid-fields-store-their-values-in-typed-columns) |
| `bytes` | [`bytes` fields](#bytes-fields-get-a-binary-column) |

For an Elasticsearch index, change the mapping with the steps in
[Elasticsearch](#reindex-an-elasticsearch-index).

Until you convert the column:

- **PostgreSQL**: A `float` and a `Decimal` fail to load. So does a `datetime`
  whose text has an offset with no minutes, such as `+00`. A `list[str]` loads the
  single characters of its text and raises no error.
- **SQLite**: A `False` loads as `True`. A filter compares the text of a
  `datetime`, so it can miss a value that 0.18 saved, or return a wrong row.
  A range filter on an `int` or a `float` compares text, as it did in 0.18.

### Convert the columns

In these examples, `shipment` has these optional fields, each typed by a `type`
statement: `starts_at` is a `datetime`, `due_on` is a `date`, `quantity` is an
`int`, `weight` is a `float` and `express` is a `bool`. The column of a value
object's field, such as `window_starts_at`, takes the same statements.

1. Stop every process that writes to the table.
2. Follow the part below for your database.
3. Start the application on Protean 0.19.

#### PostgreSQL

Run the statements in one database session. The time zone setting makes
PostgreSQL read a `datetime` that has no offset as UTC:

```

SET TIME ZONE 'UTC'; ALTER TABLE shipment ALTER COLUMN starts_at TYPE timestamp USING starts_at::timestamptz AT TIME ZONE 'UTC'; RESET TIME ZONE; ALTER TABLE shipment ALTER COLUMN due_on TYPE date USING due_on::date; ALTER TABLE shipment ALTER COLUMN quantity TYPE integer USING quantity::integer; ALTER TABLE shipment ALTER COLUMN weight TYPE double precision USING weight::double precision; ALTER TABLE shipment ALTER COLUMN express TYPE boolean USING express::boolean;

```

For a `Decimal`, a `list[str]` or a `dict`, use the `quantity` statement with
`numeric`, `varchar[]` or `json` in place of `integer`. For a `Decimal` with a
`precision` and a `scale`, write them, as in `numeric(19, 4)`. For a list of
another item type, convert the column to `varchar[]` first. Then see
[Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).

#### MySQL and MariaDB

```

ALTER TABLE shipment MODIFY starts_at DATETIME(6) NULL; ALTER TABLE shipment MODIFY due_on DATE NULL; ALTER TABLE shipment MODIFY quantity INTEGER NULL; ALTER TABLE shipment MODIFY weight FLOAT NULL; ALTER TABLE shipment MODIFY express BOOL NULL;

```

Write `NOT NULL` in place of `NULL` for a required field. For a `Decimal`, write
`NUMERIC` with the field's `precision` and `scale`, as in `NUMERIC(19, 4)`. For a
`list` or a `dict`, write `JSON`. 0.18 failed to save a value of either type, so
the column holds only `NULL`.

0.18 dropped the offset of a `datetime` and kept its local time. 0.19 reads the
value as UTC. When the application saved another offset, change those values to
UTC first.

#### SQL Server

```

ALTER TABLE shipment ALTER COLUMN starts_at DATETIME2 NULL; ALTER TABLE shipment ALTER COLUMN due_on DATE NULL; ALTER TABLE shipment ALTER COLUMN quantity INTEGER NULL; ALTER TABLE shipment ALTER COLUMN weight FLOAT NULL; ALTER TABLE shipment ALTER COLUMN express BIT NULL;

```

The notes for MySQL on `NOT NULL`, `Decimal` and offsets apply here too. For a
`list` or a `dict`, write `NVARCHAR(max)`. 0.18 saved an empty string in place of
each `list`, so its items are lost. Set each such row to `NULL`, or to `[]` for a
required field.

#### SQLite

In such a column, 0.18 saved a `datetime`, `date`, `int`, `float`, `bool` or
`bytes` value. It failed to save a `Decimal`, `list`, `dict`, `time`, `timedelta`
or `uuid.UUID` value, so those columns hold only `NULL`. SQLite cannot change a
column's type, so rebuild the table. For a database under schema
migrations, follow [Schema migrations](#migrate-shared-type-columns) in place of
these steps.

1. Copy the database file.
2. Drop each index that an `Index` declares on the table. Then rename the table:

```

ALTER TABLE shipment RENAME TO shipment_old;

```
3. Run `domain.setup_database()`, so Protean creates `shipment` and its indexes.
4. Copy the rows. A `datetime` becomes UTC text with no offset, which is the text
that 0.19 saves:

```

INSERT INTO shipment (id, starts_at, due_on, quantity, weight, express, \_version) SELECT id, strftime('%Y-%m-%d %H:%M:%S', substr(starts_at, 1, 19) || CASE WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 27) ELSE substr(starts_at, 20) END) || CASE WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 20, 7) ELSE '.000000' END, due_on, quantity, weight, express, \_version FROM shipment_old;

```
5. List each `datetime` that SQLite could not read, such as one whose offset has
seconds. Write its UTC value to `shipment` by hand:

```

SELECT old.id, old.starts_at FROM shipment_old AS old JOIN shipment AS new ON new.id = old.id WHERE old.starts_at IS NOT NULL AND new.starts_at IS NULL;

```

For a required field, the `INSERT` in step 4 fails on such a value. Correct
the value in `shipment_old` first.
6. Drop the old table:

```

DROP TABLE shipment_old;

```

#### Schema migrations

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each column whose type changes. Edit the migration
before you run `protean db upgrade`:

- **PostgreSQL**: Add the cast to each call, such as
`postgresql_using="quantity::integer"`. For a `datetime`, add
`postgresql_using="starts_at::timestamptz AT TIME ZONE 'UTC'"`. Run
`SET TIME ZONE 'UTC'` with `op.execute(...)` before the call, and
`RESET TIME ZONE` after it.
- **MySQL, MariaDB and SQL Server**: The call needs no change.
- **SQLite**: The generated call turns a `datetime` or a `date` into its year, so
`2026-01-01 09:00:00+00:00` becomes `2026`. Keep the text in a second column.
Add these lines at the start of `upgrade()`. The first statement stops the
migration before it changes the table when SQLite cannot read a `datetime`,
such as one whose offset has seconds:

```

# fragment

unread = op.get_bind().exec_driver_sql( """ SELECT id, starts_at FROM shipment WHERE starts_at IS NOT NULL AND datetime(substr(starts_at, 1, 19) || CASE WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 27) ELSE substr(starts_at, 20) END) IS NULL """ ).all() if unread: raise ValueError(f"SQLite cannot read these datetimes: {unread}") op.execute("ALTER TABLE shipment ADD COLUMN starts_at_text VARCHAR") op.execute("ALTER TABLE shipment ADD COLUMN due_on_text VARCHAR") op.execute("UPDATE shipment SET starts_at_text = starts_at, due_on_text = due_on")

```

Add these lines at the end of `upgrade()`:

```

# fragment

op.execute( """ UPDATE shipment SET due_on = due_on_text, starts_at = strftime('%Y-%m-%d %H:%M:%S', substr(starts_at_text, 1, 19) || CASE WHEN substr(starts_at_text, 20, 1) = '.' THEN substr(starts_at_text, 27) ELSE substr(starts_at_text, 20) END) || CASE WHEN substr(starts_at_text, 20, 1) = '.' THEN substr(starts_at_text, 20, 7) ELSE '.000000' END """ ) op.execute("ALTER TABLE shipment DROP COLUMN starts_at_text") op.execute("ALTER TABLE shipment DROP COLUMN due_on_text")

```

When the migration raises `ValueError`, replace each listed value with its UTC
value, such as `2026-01-01 03:06:32+00:00` for `2026-01-01 09:00:00+05:53:28`.
Then run `protean db upgrade` again.

#### A value object

In 0.18, a field such as `dropoff: Place | None`, with `type Place = Address`,
had one text column named `dropoff`. It now has one column for each field of the
value object, such as `dropoff_city`. PostgreSQL, SQL Server and SQLite failed to
save a value to the old column. MySQL and MariaDB stored text such as
`Address object ({'city': 'Pune'})`.

1. Add a column for each field of the value object, with the type that a new
 table has.
2. On MySQL and MariaDB, copy each part of the stored text to its column.
3. Drop the old column.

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

On every adapter, `contains` on a list or set field now raises `IncorrectUsageError` for a
[single item](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields),
such as `tags__contains="a"`. It also raises for an empty list and for a list that holds
`None`, which only the memory adapter matched.

On SQLite, MySQL, MariaDB and SQL Server, `contains`, `any` and `overlap` on a list or set
field now [raise `NotImplementedError`](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields).
On SQLite, `any` and `overlap` raised `AttributeError` before.

A list, tuple or set value for `contains` on a string field with no `choices` now raises
[`IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/adapters/database/#required-lookups).

On Elasticsearch, a list or set field of `str`, `uuid.UUID`, `str`-valued Enum or `str`
choice items now maps to
[`text` with a `wildcard` sub-field named `keyword`](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping).
Elasticsearch used to choose the mapping of such a list field from the first item it
stored. Protean 0.18 mapped a set field to `keyword`.

### Who is affected

- **A filter that passes one item to `contains` on a list or set field**: The
filter raises `IncorrectUsageError`.
- **A filter that passes a list to `contains` on a string field with no `choices`**:
The filter raises `IncorrectUsageError`.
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
lookups [compare single words](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) and raise no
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
before you reindex. In step 3, check that the field has the type `keyword`.

---

## `exact` and `in` on a list or set field compare the whole collection

On a list or set field, such as `tags: list[str]`, `exact` and `in` now compare
the [whole collection](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields).
`exact` takes one collection, and `in` takes a list of collections.

The adapters used to read these filters in different ways:

- MySQL found no row for `tags=["a", "b"]`, and none for a filter by a whole
  `dict` value.
- Elasticsearch matched one item, so `tags="a"` matched `["a", "b"]`.
- Each other adapter found no row for `tags="a"`, or raised a database error.
- On some adapters, a list field filtered by an equal tuple found no row. A set
  field filtered by the same items in another order found no row either.
- SQL Server ignored case for `in` on a list, set or `dict` field. It now
  compares case.

On every adapter, `exact` and `in` on a list or set field now raise
[`IncorrectUsageError` for a single item](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields), such as `tags="a"` or
`tags__in=["a", "b"]`.

Two databases cannot compare every collection, and now raise `NotImplementedError`:

- Elasticsearch raises for
  [`exact` and `in` on a list or set field](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#limitations).
- PostgreSQL raises for `in`, and for `exact` with any value except `None`, on
  [a field it stores as `JSON`](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields). A filter
  by a collection or a dict raised a database error before.

### Who is affected

- **A filter that passes one item to `exact` or `in` on a list or set field**:
  The filter raises `IncorrectUsageError`.
- **A filter by a whole collection or `None` with `exact` or `in` on a list or
  set field on Elasticsearch**: The filter raises `NotImplementedError`.
- **A filter with `in` on a list, set or `dict` field on SQL Server**: The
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
the aggregate with no value object raised `IntegrityError`. This 0.18 code
shows the case:

```

# fragment

class Money(ValueObject): amount = Float(required=True) currency = String(max_length=3)

class Order(Aggregate): customer = String(required=True) discount = ValueObjectField(Money)

```

On SQLite, the error read:

```

sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) NOT NULL constraint failed: order.discount_amount

```

A column is now [NOT NULL only when both fields are required](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form):
the value object field and the inner field. The value object's own validation still
rejects a `Money` with no `amount`.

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
To find a child by its value object, compare the whole value, as in
`next(line for line in order.lines if line.return_address == Address(city="Pune"))`.

These cases now raise `IncorrectUsageError`:

- Two fields [store a column with the same name](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form).
  Rename one of the fields.
- A database model
  [stores two inner fields of one value object under one name](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns).
  Give each its own stored name in the
  [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).
- An `Index` [names the value object field](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#validation). The
  message lists the paths to name instead.
- A save stores a subclass of the declared value object that
  [adds fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form). Assign the declared class, or
  declare the field with the subclass.

A value object declared by annotation, as in
`shipping_address: Address | None = None`, is now stored in one column per
inner field. The SQL adapters used to store it pickled in one column. The
Elasticsearch adapter used to store it under one `shipping_address` key, and now
stores keys such as `shipping_address_city`.

The new storage changes these behaviours of an annotated value object:

- With `field(unique=True)`, the repository checks before each save that no other
  record holds the same value. The check also covers a field that 0.18 code
  declares as `ValueObject(Email, unique=True)`. After the rewrite, that field
  rejects a second record with the same value.
  [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint)
  states when a SQL database enforces the uniqueness too.
- A query must
  [name an inner field by its path](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form), as in
  `filter(shipping_address__city="Pune")`.
- A saved `Address()` with every field `None` used to load as that `Address()`. In an
  `Address | None` field, it now
  [loads as `None`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form).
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

`protean upgrade` rewrites a 0.18 declaration such as `ValueObject(Address)`.
Change each keyword and attribute use by hand, as the example shows.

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
`alter_column()` calls.

The block replaces only the operations on the `opens` columns and their unique
constraints. Keep every other operation in the generated `upgrade()`, such as a
change to the `id` column or to another table.
4. Run `protean db upgrade`.

---

## A unique value object gets a database constraint

A field with `unique=True` that holds a value object now gets a
[`UNIQUE` constraint](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) over the columns of the value
object on every SQL database. Two saves that run at the same time can no longer store
the same value. The database refuses the second, and the save raises
`TransactionError`. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that
declares the one column of a value object without renaming it must set `unique=True` on
it. A value object whose fields are all `@computed` gets no constraint, and only the
repository checks it.

On SQL Server, only one row can hold `None` in an optional unique value object field.

`domain.init()` now raises `IncorrectUsageError` when a field of the unique value object
breaks [the rule of `unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). To pass the check,
change the value object:

- Make each of these fields required, as in `number: str = field(max_length=15)`.
- Replace a field whose `serializer` returns `str` with a `str` field that has a
`max_length`.
- When a field must stay optional or hold a collection, move the fields that
identify the value into a value object of their own, and set `unique=True` on
that one.

On MySQL, MariaDB and SQL Server, Protean raises it too for a column that
[cannot be a key](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). On MySQL and MariaDB, it also raises when
[the widths of the columns](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#string-columns-used-as-keys)
add up to more than the limit of a key. To fix either error, declare a bounded type that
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

---

## A field named `element_type` raises

`element_type` is now a
[reserved field name](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md). A class that declares a field with
this name, or takes one from a mixin, raises `IncorrectUsageError`.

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
the stored name in its
[database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).
Write `category = sa.Column("element_type")` for a SQL database, or
`category = "element_type"` for Elasticsearch.
3. On a value object that such an element holds in a field `label`, keep the
column under `label_category` in the database model of that element, as in
`label_category = sa.Column("label_element_type")`.
4. When the 0.18 code declared the field with a bare annotation or a scalar call such
as `String()`, correct each stored value that holds the element's kind.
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

class BookAdded(Event, part_of=Book): __version__ = 2 book_id: str | None = None label: Label | None = None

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

The refusal covers
[each field that holds a value object or a child entity](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#nested-dicts),
also inside a list, a set or a dict. That section lists the calls that refuse a dict.
A [process manager field](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) runs
fewer checks. A field that holds free-form JSON, such as `dict[str, Any]` or
`list[Any]`, still takes a dict.

### Who is affected

- Code that passes a request body to a constructor, as in `PlaceOrder(**payload)`,
  when the body holds a nested dict.
- A command handler that passes the plain dicts of a `list[Any]` field to a list of
  child entities, as in `Order(items=command.items)`.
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

Protean now builds an event or a command from its stored message in
[rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode). A stored nested dict
needs no change. A stored message raises `DeserializationError` when it has no value for a
[field that rebuild mode requires](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode),
such as a `timestamp()` field or an identifier.

When you added such a field after the messages were stored, write an
[upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) that adds the value.

A stored process manager can hold the
[dict of a value object that no longer builds](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#process-manager).
Assign a new value object to the field in a handler to replace the dict.

---

## `Custom` becomes `field(converter=..., serializer=...)`

Protean 0.19 removes `Custom`, so `from protean.fields import Custom` raises
`ImportError`. `protean upgrade` rewrites a `Custom` field as an annotation with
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

### Pass the annotation to `run_custom_field_conformance`

`run_custom_field_conformance` takes the annotation and the `field()` call as two
arguments. Change each call by hand:

```

# fragment

# Before

run_custom_field_conformance( Custom( Color, validators=[PlainValidator(parse_color)], serializers=[PlainSerializer(dump_color, return_type=str)], required=True, ), valid_input="#3366ff", expected=Color("#3366FF"), invalid_input="not-a-color", )

# After

run_custom_field_conformance( Color, field(converter=parse_color, serializer=dump_color), valid_input="#3366ff", expected=Color("#3366FF"), invalid_input="not-a-color", )

```

The [conformance reference](https://docs.proteanhq.com/dev/reference/testing/conformance/#custom-field-conformance)
lists the arguments and the errors.

### Finish the rewrite by hand

Some rewritten fields need a change by hand, and their class raises `IncorrectUsageError`
until you make it. A finding at the field names the change.
[Custom types](https://docs.proteanhq.com/dev/reference/cli/upgrade/#custom-types) lists each finding, and the errors that no
finding reports. The class raises those errors when it loads.

The command cannot tell that a class is an Enum or a value object when the class or its
base class comes from another package. Remove `converter=` and `serializer=` from a field
over such a type.

**The converter runs on fewer values.** Protean calls it only with a value that is
neither `None` nor an instance of the class. Protean 0.18 called the `PlainValidator`
function with an instance too, and with `None` when the field was required. Move a
check of an instance into `validators=[...]`.

The command leaves some calls unchanged, and exits `1`. One example is `Custom(list)`,
which states no item type.
[Custom fields left unchanged](https://docs.proteanhq.com/dev/reference/cli/upgrade/#custom-fields-left-unchanged) lists each
call and the form to write.

---

## Queries and indexes take domain names

Every query, sort and index now [names the attributes of the domain](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns). A stored name
raises an error, on every adapter:

```

# fragment

shipments.query.filter(destination_city="Pune")

# KeyError: "`destination_city` on `Shipment` is a stored name, and a query

# takes the domain name: `destination__city`"

```

Change each name by this table:

| Attribute in the 0.18 code | In 0.18 | In 0.19 |
| --- | --- | --- |
| A value object's attribute | `destination_city` | `destination__city` |
| A `Reference` field `order`, when the identifier of `Order` is `id` | `order` or `order_id` | `order_id` |
| A `Reference` field `order`, when the identifier of `Order` is `order_code` | `order` or `order_order_code` | `order_order_code` |
| The link of a child, when the identifier of `Order` is `order_code` and you change `items = HasMany(Item)` to `items: list[Item]` with no `via` | `order` or `order_order_code` | `order_id` |

[Query and index names](#query-and-index-names) lists the names of a field that set
`referenced_as`. A query still names every other plain field by its field name, and
[each link of a child by its own name](https://docs.proteanhq.com/dev/reference/fields/association-fields/#link-name-in-a-query).
`raw()` queries still name the stored columns.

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
  parent object such as `order`, or a child entity field. The error comes from the
  call that takes the name. In 0.18, an unknown name inside a positional `Q` or an
  `F` raised when the query ran. In a positional `Q` on Elasticsearch, it matched nothing.
  `only()` on a child entity field used to raise `NotSupportedError`.
- **`Index`** raises `IncorrectUsageError` at `Domain.init()` for the same
  names. The check now covers `where` as well as `fields`, `desc` and
  `include`.
- **A projection's `order_by` option** raises `IncorrectUsageError` at
  `Domain.init()` for the same names.
- **An `F` inside a collection**, as in `filter(retries__in=[F("cap")])`, raises
  [`IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/api/queryset/#f). Pass the `F` as the whole value of a lookup
  such as `gt`.
- **An element with two attributes under one query name**
  [raises `IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns) at `Domain.init()`. A field `ship__city` beside a value
  object `ship` with the attribute `city` is such a pair. Rename one of the
  fields.
- **A stored name that starts with `-`**, such as `reference = sa.Column("-ref")` in
  a database model, [raises `IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns).
- **A [`Record`](https://docs.proteanhq.com/dev/reference/api/queryset/#record) from `only()`** holds each value under its domain
  name, on every adapter.
- **Elasticsearch fields with another stored name** get one correction.
  `delete_all()` on the field deletes the matching documents. In 0.18, it matched
  nothing.

### Database index names

An index on `destination__city` gets the default name the index on
`destination_city` had, such as `ix_shipment_destination_city`, so the database
needs no change. [Naming](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#naming) states the one exception.

This declaration changes the default name of the index:

| In 0.18 | In 0.19 | Default name in 0.18 | Default name in 0.19 |
| --- | --- | --- | --- |
| `Index("order")`, for a `Reference` field, when the identifier of `Order` is `id` | `Index("order_id")` | `ix_shipment_order` | `ix_shipment_order_id` |

To keep the existing index, pass its name, as in
`Index("order_id", name="ix_shipment_order")`.

`protean upgrade --check` reports a stored name in a query as `STORED_NAME_QUERY_KEY` and
the name of a `Reference` field as `ASSOCIATION_NAME_QUERY_KEY`. Run it before you
rewrite the source, because it reads `referenced_as` names and `Reference` fields only
from the old declarations.
[Which names the rules read](https://docs.proteanhq.com/dev/reference/cli/upgrade/#which-names-the-rules-read) lists the calls and the
names that the command does not report. Search the
queries and indexes in the code for each of these names, then run the tests:

- each value object field name followed by one underscore, such as
  `destination_`;
- each stored name that a `referenced_as` set;
- each `Reference` field name used as a query name, such as `filter(order=...)`.

---

## Identifier columns are NOT NULL, and indexes on optional fields gain a sort index

A plain index cannot serve an ascending sort on an optional field on SQLite, MySQL,
MariaDB and SQL Server, because Protean
[places empty fields last](https://docs.proteanhq.com/dev/reference/adapters/database/#sort-order-of-empty-fields). Two schema
changes let an index serve these sorts.

The SQL adapter now declares each
[identifier column NOT NULL](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifier). PostgreSQL, MySQL, MariaDB and
SQL Server already stored a primary key as NOT NULL, so only SQLite tables change.

On SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server, each declared `Index` that
covers an optional field gains a second index, such as `ix_order_placed_at_nl`. On MariaDB
and SQL Server, the table also gains a generated column for each such field.
[Sort indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#sort-indexes) states the names, the columns and the key limits.

The outbox table gains three sort indexes by the same rule. Each outbox insert and status
update writes them.

```

[databases.default] provider = "sqlite" database_uri = "sqlite:///app.db" null_sort_indexes = false

```

To build only the declared indexes, set `null_sort_indexes = false` on the database.
Sorts return the same order either way. On a database that already has sort indexes, the
next generated migration [drops them](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#sort-indexes). A table
that declares an `Index.from_sql` without a `name` keeps its sort indexes, and you drop
them by hand.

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
table.

A migration generated on MySQL 8.0.13 or later
[can fail on an earlier server](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#configuration). When your
environments run MySQL on both sides of 8.0.13, set `null_sort_indexes = false` to keep
one schema.

---

## Two events or commands with one class name raise at `domain.init()`

An event or command's [type string](https://docs.proteanhq.com/dev/reference/ir-specification/#message-type-string-__type__)
is `Domain.ClassName.vN`. Before 0.19, a domain could register two events or commands
with one class name, such as a `Cancelled` event in an `orders` module and
another in a `shipments` module. At one version, both classes got one type
string, and a stored message of either class loaded as the class registered
last. At different versions, their upcasters joined one chain.

`domain.init()` now
[raises `ConfigurationError`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#type-strings) when two events or commands share a class name, at any
versions. The message names each class by its module and class name:

```

# fragment

class Cancelled(Event, part_of=Order): # in orders/events.py order_id: str

class Cancelled(Event, part_of=Shipment): # in shipments/events.py shipment_id: str

# ConfigurationError: {'element': 'Events and commands in domain `Shop` must

# have unique class names: `Cancelled` (event orders.events.Cancelled, event

# shipments.events.Cancelled). Rename one class, or keep the newest version and

# add an upcaster from each older one.'}

```

The check also counts the [fact events and transition events](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#type-strings) that the domain
generates. When the message names one file under two module paths, such as
`shop.orders.events` and `orders.events`, import the module under one path.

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

class OrderPlaced(Event, part_of=Order): __version__ = 2 order_id: str currency: str = "USD"

class UpcastOrderPlacedV1ToV2( Upcaster, event_type=OrderPlaced, from_version=1, to_version=2, ): def upcast(self, data: dict) -> dict: data["currency"] = "USD" return data

```

`domain.init()` also [raises `ConfigurationError` for an upcaster](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#upcaster) whose
`event_type` is another class with the name of a registered event or command. Before
0.19, the upcaster joined the chain of the registered class. Pass the registered class as
`event_type`.

An upcaster [raises `IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#upcaster) for a `from_version` or `to_version` of
`True` or `False`. Before 0.19, it read `True` as version 1. Write the version as an
integer.

---

## A `uuid` identity is a `UUID` object

Before 0.19, a domain with `identity_type = "uuid"` gave the added `id` the
text of a UUID. An `auto()` field annotated `uuid.UUID` already held a
`uuid.UUID` object.

The added `id` now holds a [`uuid.UUID` object](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types).
`to_dict()` and event and command payloads still write the text, so the data Protean
writes does not change. The constructor and a repository's `get()` now
[raise `ValidationError` for text that is not a UUID](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#automatic-identity-field).

`_create_new()` now converts the identity as the constructor does. An
identifier annotated `uuid.UUID` gets a `UUID`, where it got text before.

On an `integer` domain, a `UUID` passed as `id` now raises `ValidationError`, as
[An `integer` identity is an `int`](#an-integer-identity-is-an-int) describes.
Before 0.19 it became text.

### Who is affected

- **Code that compares a `uuid` identity with text**: A `UUID` never equals
  its text, so `customer.id == "9cf4ddc4-..."` is now `False`. Compare with
  `str(customer.id)` or with a `UUID`.
- **Code that uses the identity as a dict key or in a set beside text**:
  Convert the text with `uuid.UUID(...)`, or the identity with `str(...)`.
- **Code that passes the identity where text is required**, such as string
  concatenation or a library that checks for `str`: Pass `str(customer.id)`.
- **Code that passes the identity to a field annotated `str`** on an event, a
  command or an aggregate: That field raises `ValidationError` ("Input should be
  a valid string"). Annotate the field `uuid.UUID`, or pass `str(customer.id)`.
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
- **Code that builds or loads objects outside a domain context**: Text passed as the added
  `id` [stays text there](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#automatic-identity-field). Build and
  load objects inside `domain.domain_context()`.

---

## An `integer` identity is an `int`

Before 0.19, a domain with `identity_type = "integer"` kept text passed as the
added `id`. The schema that `protean schema generate` writes for that `id`
accepts only an integer.

The constructor now turns digit text into an `int`. It raises `ValidationError`
for any other value that is not an `int`:

```

# fragment

Customer(id="42").id # 42 Customer(id="legacy-1")

# ValidationError: {'id': ["'legacy-1' is not a valid integer"]}

```

[Automatic identity field](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#automatic-identity-field)
states which other calls and lookups convert the text.

An identifier you declare, such as `ref: str = field(identifier=True,
max_length=50)`, is unchanged.

### Who is affected

- **Stored text ids**: A stored `id` such as `"legacy-1"` raises
  `ValidationError` when Protean loads its document, its event-sourced aggregate,
  its cached projection, or its row from a column that holds text. A custom
  database model can declare such a column. The column that Protean creates on a
  SQL provider is `INTEGER`, so its rows are unaffected. Reading a stored fact
  event that holds it raises `DeserializationError`. Digit text such as `"42"`
  loads as the `int` `42`.
- **Stored digit text with leading zeros**: `get("007")` now looks up `7`. It
  misses a cached projection, an Elasticsearch document or an event stream stored
  under `007`. `exists("007")` on a view returns `False` for that projection.
- **A custom database model that declares a text `id` column**: `get("42")` now
  compares the column with an `int`. PostgreSQL refuses the comparison, and
  `get()` raises `sqlalchemy.exc.ProgrammingError`. On SQLite, `get("007")`
  misses a row stored under `007`. Change the column to an integer type.
- **An `identity_function` that returns text**: Creating an object raises
  `ValidationError`, unless the text is digit text. Return an `int`.
- **Code that compares the `id` with digit text**: `customer.id == "42"` is now
  `False` for a customer created with `id="42"`. Compare with the `int`.
- **Code that uses the `id` as a dict key or in a set beside digit text**:
  Convert the text with `int(...)`, or the `id` with `str(...)`.
- **Code that passes the `id` to a field annotated `str`** on an event, a
  command or an aggregate: For a customer created with `id="42"`, that field now
  raises `ValidationError` ("Input should be a valid string"). Annotate the
  field `int`, or pass `str(customer.id)`.
- **Code that catches `ObjectNotFoundError` from `get()`**: `get("legacy-1")`
  and `get_or_none("legacy-1")` now raise `ValidationError`. Catch
  `ValidationError` as well, or check the text first. `get()` and `exists()` on
  a view raise it too.

### Correct the stored ids

Choose one of these. Stop the application before you change stored data, and
start it again after the last step. When you change a stored event, set its
checksum as
[A `float` or `int` field rejects a boolean](#float-and-integer-fields-reject-a-boolean)
shows.

#### Rewrite the ids as integers

Do these steps before you upgrade:

1. Choose an integer for each stored text `id`.
2. Write the integer to each row or document, and to each link that points to it.
   If a custom database model declares the `id` or the link as a text column,
   change the column to an integer type in the table and in the model.

   On Elasticsearch, Protean reads the `id` from the document's `_id`, which
   cannot change in place. For each document whose `_id` differs from the text
   of its integer, index the rewritten document under that text, such as `42`,
   and delete the document with the old `_id`.
3. For an event-sourced aggregate, rename the stream from
   `<category>-<old id>` to `<category>-<integer>`, and delete the snapshot.
4. For an aggregate with fact events, rename the stream from
   `<category>-fact-<old id>` to `<category>-fact-<integer>`.
5. In each renamed stream, set `metadata.headers.stream` to the new name.
6. In each stored event, replace the old id in every field that holds it. In a
   field annotated `str`, write the digits as text, such as `"42"`. In a field
   annotated `int`, write the integer.
7. In each stored fact event, write the integer to `id`, and to the `id` of each
   child entity in the payload.
8. Delete the cached entries of each cache-backed projection that has the added
   `id`, and rebuild the projection.

#### Keep text ids

Before you upgrade, back up the database and the event store. Then upgrade
Protean, and do these steps:

1. Set `identity_type = "string"`.
2. On the `function` strategy, `Domain.init()` refuses the added `id` with that
   type on a concrete aggregate, entity or database-backed projection. Declare
   the identifier on each of these that has the added `id`:

```

# fragment

id: str = field(identifier=True, max_length=50, default_factory=next_id)

```

`next_id` is your function that returns a new text id.
3. On a SQL provider, the column of `id` changes from `INTEGER` to `VARCHAR`.
Convert that column and each link column. PostgreSQL, MySQL and MariaDB take
the `ALTER` statements for `book` in
[Convert the columns](#convert-the-columns). Write the field's `max_length` in
place of `255`, and leave out the `UPDATE` statements, which rewrite UUID
text. On SQL Server and SQLite, follow the steps below.
4. In each stored fact event, rewrite an integer `id` as text, and the `id` of
each child entity in the payload. A declared `str` identifier refuses an
`int`, so reading the event raises `DeserializationError` until you do.

On SQL Server, 0.18 created `id` as an `IDENTITY` column, which cannot change to
text. Convert a table such as `customer` in this order:

1. Find the names of the table's primary key and `UNIQUE` constraints in
`sys.key_constraints`.
2. Copy the ids to a new column. Run the statements in a client that reads `GO`,
such as `sqlcmd`. Leave out the two `UNIQUE` statements when `id` has no such
constraint:

```

ALTER TABLE customer DROP CONSTRAINT \<primary_key_name>; ALTER TABLE customer DROP CONSTRAINT \<unique_name>; ALTER TABLE customer ADD new_id VARCHAR(50); GO UPDATE customer SET new_id = CAST(id AS VARCHAR(50)); ALTER TABLE customer ALTER COLUMN new_id VARCHAR(50) NOT NULL; ALTER TABLE customer DROP COLUMN id; GO EXEC sp_rename 'customer.new_id', 'id', 'COLUMN'; GO ALTER TABLE customer ADD PRIMARY KEY (id); ALTER TABLE customer ADD UNIQUE (id);

```
3. Convert each link column in place, because it is not an `IDENTITY` column. SQL
Server refuses to alter a column that an index uses, so drop such an index
first and create it again after. For an `orders` table with the link
`customer_id`:

```

ALTER TABLE orders ALTER COLUMN customer_id VARCHAR(50) NULL;

```

On SQLite, rebuild a table such as `customer` in this order:

1. Drop each index you declared on the table, because an index keeps its name
when the table is renamed. Then rename the table:

```

DROP INDEX IF EXISTS ix_customer_name; ALTER TABLE customer RENAME TO customer_old;

```
2. Run `domain.setup_database()`, so Protean creates `customer` and its indexes.
3. Copy the rows, and drop the old table. Cast each link column the same way as
`id`:

```

INSERT INTO customer (id, name, \_version) SELECT CAST(id AS TEXT), name, \_version FROM customer_old; DROP TABLE customer_old;

```

---

## A child with a `Reference` to another class gains a parent link

Before 0.19, a child entity that declared a `Reference` to any class got no link
to its parent. In 0.19, Protean adds the parent object and the link to every child.
In this example, `OrderItem` now has an `order` attribute and stores the link
`order_id`. A child that declares a field with one of these names now
[raises `IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#link-to-the-parent).

```

# fragment

# Before

class OrderItem(Entity, part_of=Order): warehouse = Reference(Warehouse)

# After

class OrderItem(Entity, part_of=Order): warehouse_id: str | None = None

```

Add the link column, such as `order_id`, to the child's table before you
deploy. On a SQL database, `protean db migrate -m "..."` writes the migration.

---

## A `float` or `int` field rejects a boolean

A `float` or `int` field accepted `True` and `False` and stored them as
`1.0` and `0.0`, or `1` and `0`. A `list[float]` or `list[int]` field did the same
for each element. A flag passed to a numeric field by mistake was saved as a
number with no error.

The fields now
[reject `True` and `False` with a `ValidationError`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#integer) keyed on
the field name. `decimal.Decimal` and `bool` fields are unchanged.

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

An event stored before 0.19 with `true` or `false` in a `float` or `int`
field now raises `DeserializationError` when it is read back. Correct the
stored data, or raise the event's version and register an upcaster from the
old version to the new one that converts the value to a number. When you
correct a stored payload in place, also set `metadata.envelope.checksum` to
`MessageEnvelope.compute_checksum(corrected_payload)`, imported from
`protean.utils.eventing`. Protean checks the checksum when it reads the event,
and a payload that no longer matches raises `DeserializationError`. See
[Bump the version and write upcasters](https://docs.proteanhq.com/dev/guides/evolving-events/#bump-the-version-and-write-upcasters).

---

## `datetime` fields hold UTC-aware values

A `datetime` field kept the value it was given. A naive value stayed naive, and
an aware value kept its offset. SQLite, MySQL, MariaDB and SQL Server returned a
UTC-aware value on load. PostgreSQL returned a naive value, and the memory
provider returned what was saved. A value read after a load could then differ
from the same value before the save. A field that declared naive `choices`
rejected the aware value that SQLite, MySQL, MariaDB or SQL Server returned on
load.

A `datetime` field now holds every value as a UTC-aware `datetime`. The field
reads a naive value as UTC and converts an aware value to UTC. A naive string,
such as `"2026-01-01T09:00:00"` in a stored event payload, is read as UTC too.
[`datetime`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime) lists the fields and the collections that
the rule covers, and the fields that it skips. [`list`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#list)
covers a collection of `datetime | None`.

A plain value over a field inherited from another Protean element, such as
`at = datetime(2026, 1, 1)` on a plain mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

The rule also covers
[the fact event class](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime) of an aggregate with
`fact_events=True`.

The save of such an aggregate now raises `ValidationError` for some values that a
[`@computed` method returns](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields), such as a
`datetime` outside the supported range in UTC.

A fact event stored before the upgrade can hold a naive `datetime`. A projector
now reads that value as UTC when the copy follows the rule. In a projector that
compares it with a naive value, compare with an aware value instead. The value
of a copy that skips the rule stays naive.

```

# fragment

meeting = Meeting(at=datetime(2026, 1, 1, 9)) meeting.at

# datetime.datetime(2026, 1, 1, 9, 0, tzinfo=datetime.timezone.utc)

```

`update_all()`, `claim()` and a filter now
[convert each `datetime` in a list, set or dict field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime)
the same way.

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON
text. A row saved before the upgrade can hold a `datetime` there with no offset,
or with an offset other than UTC. The row loads in UTC, but an `exact` or `in`
filter on the list, set or dict field does not find it.

A stored `datetime` that falls outside the supported range in UTC, such as
`9999-12-31T23:59:59-05:00`, fails to load. Correct its text in the database
before you rewrite the rows.

A stored fact event fails to load when a field that follows the rule holds such a
value. It also fails to load when a set field has fewer items than its
`min_length`, after equal instants count as one. Correct the stored payload and
its checksum, as [the entry on boolean values](#float-and-integer-fields-reject-a-boolean)
describes.

To rewrite the text of a `slots` list, assign the field a copy of its value and
save each row. The script skips a row that holds the JSON value `null`, which
loads as `None`.

When the field was unique in 0.18, drop its constraint first, as
[Replace a unique list or set field in an existing table](#replace-a-unique-list-or-set-field-in-an-existing-table)
shows. With the constraint in place, the save fails for the second of two rows that
hold the same instants.

```

# fragment

with domain.domain_context(): repository = domain.repository_for(Meeting) for meeting in repository.query.filter(slots\_\_isnull=False).limit(None): if meeting.slots is None: continue meeting.slots = list(meeting.slots) repository.add(meeting)

```

For a set field, use `set(meeting.slots)`. For a dict field, use
`dict(meeting.slots)`. A value object is immutable, so for a collection inside
one, build a new value object from its values and assign it to the aggregate's
field.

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
returns `False`. Check each `==` against a `datetime` field too.

A field declared with `default_factory=datetime.now`, or a 0.18 field with
`default=datetime.now`, now
[reads the host's local time as UTC](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime). Declare
`at: datetime = field(default_factory=lambda: datetime.now(UTC))` instead.

A field with `datetime` choices now reads a naive choice as UTC, and the JSON schema and
the IR [list each choice in UTC](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime). A committed `.protean/ir.json` goes stale when it
lists a datetime choice that is naive or not in UTC, so regenerate it. A field with
datetime `choices` now also accepts a string, such as
`"2026-01-01T09:00:00+00:00"`, that parses to one of the choices. A timestamp, such
as `0`, still fails the choice check.

PostgreSQL now stores a `datetime` value in UTC, whatever the session time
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
`field()`, now [holds only a time with no `tzinfo` or UTC offset](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#time-and-timedelta):

```

# fragment

class Shop(Aggregate): opens: time

Shop(opens=time(9, tzinfo=UTC))

# ValidationError: {'opens': \['A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive `time`, and keep the time zone in a field of its own'\]}

```

A plain value over a field inherited from another Protean element, such as
`opens = time(1)` on a plain mixin,
[replaces only the default](#a-plain-value-over-an-inherited-field-keeps-the-fields-rules).

A field [skips the rule](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#time-and-timedelta) when
the element takes it from a Pydantic model that is not a Protean element, or when a plain
mixin annotates it without `field()`. To apply the rule, declare the field on the element
class.

These uses now raise too:

- **Text with an offset, such as `"09:00:00Z"`**: `ValidationError`.
- **A number, such as `3600`**: `ValidationError`. The field read it as seconds after
  midnight UTC.
- **A `time` with a `tzinfo` in a repository query's filter or in an `update_all()`**:
  `ValidationError`.
- **A choice with a `tzinfo`**: `IncorrectUsageError`.
- **A default with a `tzinfo`**: `IncorrectUsageError`.
  [Other rules](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#time-and-timedelta) apply to the
  value that a default function returns and to a field with a Pydantic validator.

### Keep the time zone in its own field

[Store the time zone in a second field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#time-and-timedelta), such as `time_zone: str`.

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

Such a `str` field with no `| None`, each item of a `list[str]` or `set[str]`, and a
collection field with no default now
[refuse an empty value](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style). A `str` field
with no `| None` and no `min_length` raises `IncorrectUsageError` when it declares the
default `""`, `max_length=0` or the choice `""`. The IR and each fact event
[record the `min_length`](https://docs.proteanhq.com/dev/reference/ir-specification/#field-attributes) of these fields.

An error on a list or set item now starts with
[the item's name](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style):

```

# fragment

class Calendar(Aggregate): slots: list[str]

Calendar(slots=["09:00", 1])

# ValidationError: {'slots': ['item 1: Input should be a valid string']}

```

```

# fragment

class Note(Aggregate): body: str slots: list[str]

Note(body="", slots=[])

# ValidationError: {'body': \['String should have at least 1 character. To accept an empty value, set `min_length=0` on the field'\],

# 'slots': \['List should have at least 1 item after validation, not 0. To accept an empty value, set `min_length=0` on the field'\]}

Note(body="Call back", slots=["09:00", ""])

# ValidationError: {'slots': \['item 1: String should have at least 1 character. To accept an empty item, set `min_length=0` in a shared type for the items'\]}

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
[prefixes each of these values with the domain name](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#event-handler)
when the value has no `::`.
In a domain named `ecommerce`, `stream_category="all_orders"` registers as
`ecommerce::all_orders`, which is the category an aggregate with
`stream_category="all_orders"` writes to.

Protean still prefixes an aggregate's category
[even when it contains `::`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate). To read such an
aggregate, a handler names the prefixed category, such as
`ecommerce::billing::invoice`, or uses `part_of`.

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

Protean now raises `TransactionError` when a Unit of Work, a repository or a projection
rebuild of one domain works inside an open Unit of Work of another domain.
[`TransactionError`](https://docs.proteanhq.com/dev/reference/exceptions/#transactionerror) lists each case.

One case also raises when the event handler uses no repository of its own domain: a
synchronous event handler of one domain sends a synchronous command under another
domain's context. In 0.18, the rows of that command went to the right database. The
event handler runs after the commit, so the first domain's rows are already stored when
Protean raises the error.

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

Move the other domain's work out of a command handler or an event handler. Nested Units
of Work of one domain still join the outermost one.

When the handler of a synchronous command raises this `TransactionError`,
[no handler runs the stored command later](https://docs.proteanhq.com/dev/reference/exceptions/#transactionerror). Send the
command again outside the other domain's Unit of Work.

Rows and events written before the upgrade stay where they are. If your code ran
one of these cases, look in each domain's database for rows of the other domain.
Events of an event-sourced aggregate could go to the other domain's event store,
so look there too.

---

## A load checks every stored value

A database load and a projection cache read now build each element in the
[rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) of `from_dict`. An
identifier, a `timestamp()` field or a required `auto()` field with no stored value now
raises `ValidationError`. This load reads a row whose `placed_at` column is empty:

```

# fragment

domain.repository_for(Order).get(order_id)

# ValidationError: {'placed_at': ['Input should be a valid datetime']}

```

The build now turns each nested dict into its value object
[before the `before` validators of the outer field run](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode).
A `before` validator on a `list[LineTag]` field that renames a key of a stored dict
therefore no longer sees the dict.

The event store builds an aggregate from its snapshot in the same way. It
[discards a snapshot that breaks a check](https://docs.proteanhq.com/dev/reference/compatibility/#field-checks-validators-and-invariants),
and replays the aggregate from its events. It also discards a snapshot with no value for a
[`timestamp()` field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp).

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

`type(obj)(**obj.to_dict())`
[raises `TypeError`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#refused-input) when the class has
an `init=False` field. Pass the dict to `from_dict` with `rebuild=True`:

```

# fragment

# Before

copy = Order(\*\*order.to_dict())

# After

copy = Order.from_dict(order.to_dict(), rebuild=True)

```

---

## An event-sourced rebuild checks the state after the last event

In 0.18, every field of an event-sourced aggregate started a rebuild with `None`.
Now a field with a constant default starts with that default, unless it is the identifier
or a `timestamp()` field. A field with a `list`, `set` or `dict` factory starts with an
empty collection.
[`Aggregate`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) lists the starting value of
each field. A `ValueObjectList` field starts with `None`.

After the last event, Protean now
[checks the aggregate](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) and its child
entities once. A field that refuses `None` and still holds `None` raises
`ValidationError`:

```

{'placed_on': \['holds `None` after the last event, and the field does not accept `None`. The creation event must carry it, and its `@apply` method must set it'\]}

```

`raise_()` now makes
[the same checks at the first event](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) of a
new aggregate, and the message says "after the first event". Protean sets a `timestamp()`
field from the event's time, so no event needs to carry it.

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
- **Event that clears a required link:** An `@apply` method sets a required link to
  another aggregate, such as `customer_id: str`, to `None`. `raise_()` now raises
  `ValidationError`, and so does a load of a stream that ends with the link cleared.
  Annotate the link `str | None`, or keep its value.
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
  `retries: int = field(default=0, min_value=1)` raises `IncorrectUsageError` when
  Python creates the class. Change the default.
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
| A `to_dict()` override that adds a key, or drops a required field or the identifier | The copy refuses the added key or lacks the dropped field. A dropped child entity field passes | Return the keys of `super().to_dict()` |
| A validator that refuses its own result | The check runs the validator on the value it returned | Accept the result as input |

[`protean upgrade --check`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#old-forms-the-command-only-reports)
reports a declared field that refuses `None`, holds `None` during replay and has no
`@apply` method that assigns it. A required child entity such as `head: OrderItem` is
one such field. The finding has the code `EVENT_SOURCED_FIELD_NOT_APPLIED`.

### Carry the field on the creation event

Before, the event left out `placed_on`, and a rebuilt order held `None` in it:

```

# fragment

class OrderPlaced(Event, part_of="Order"): order_id: str customer_name: str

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

```

### Fix the events already stored

A stored event does not hold the new field. Bump the event's `__version__` and
register an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/#scenario-1-adding-a-new-required-field)
that adds the field to the older version. When a stored event carries the value
and the `@apply` method leaves it out, change only the `@apply` method.

`protean snapshot create --aggregate=Order` replays every stored order. It logs a
[warning for each stream that fails the check](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/#all-instances-of-one-aggregate).

### Rebuild the snapshots written by 0.18

A snapshot now [stores each link to another aggregate](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md), such as
`customer_id`. A snapshot written by 0.18
holds no link that the 0.18 code declared as a `Reference`. A load from it gives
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

## Generated child methods and `ValueObjectFromEntity` are removed

An aggregate or entity with a child list no longer gets the methods
`add_<field>()`, `remove_<field>()`, `get_one_from_<field>()` and
`filter_<field>()`. A call to one raises `AttributeError`. The `HasMany` field
object loses `add()`, `remove()`, `get()` and `filter()` too. Replace a call such as
`field_obj.add(order, item)` with the list call in the table below. Importing
`value_object_from_entity` from `protean` or `ValueObjectFromEntity` from
`protean.fields` raises `ImportError`.

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#child-methods-and-value-objects-made-from-an-entity)
rewrites the uses that it can resolve. Change each other use by hand:

| 0.18 | 0.19 |
| --- | --- |
| `order.add_items(item)` | `order.items.append(item)` |
| `order.add_items([first, second])` | `order.items.extend([first, second])` |
| `order.add_items([])`, which removed every child | `order.items.clear()` |
| `order.remove_items(item)` | `order.items.remove(item)` |
| `order.remove_items([first, second])` | One `order.items.remove(...)` for each child, inside `with atomic_change(order):` |
| `order.get_one_from_items(sku="pen")` | `next(item for item in order.items if item.sku == "pen")` |
| `order.filter_items(sku="pen")` | `[item for item in order.items if item.sku == "pen"]` |
| `ValueObjectFromEntity(OrderItem)` or `value_object_from_entity(OrderItem)` | A value object class that declares the fields the message carries |

Before:

```

# fragment

class Order(Aggregate): items = HasMany("OrderItem")

```
def replace(self, sku: str, quantity: int) -> None:
    self.remove_items(self.get_one_from_items(sku=sku))
    self.add_items(OrderItem(sku=sku, quantity=quantity))

def large_items(self) -> list["OrderItem"]:
    return [item for item in self.filter_items() if item.quantity >= 10]
```

class PlaceOrder(Command, part_of=Order): items = List(content_type=ValueObjectFromEntity(OrderItem))

```

After:

```

from protean import ( Aggregate, Command, CommandHandler, Domain, Entity, ValueObject, atomic_change, handle, ) from protean.fields import auto, field

domain = Domain(name="Shop")

class Order(Aggregate): id: str = auto(identifier=True) items: list["OrderItem"] = field(default_factory=list)

```
def replace(self, sku: str, quantity: int) -> None:
    found = next(item for item in self.items if item.sku == sku)
    with atomic_change(self):
        self.items.remove(found)
        self.items.append(OrderItem(sku=sku, quantity=quantity))

def large_items(self) -> list["OrderItem"]:
    return [item for item in self.items if item.quantity >= 10]
```

class OrderItem(Entity, part_of=Order): sku: str = field(max_length=20) quantity: int = 1

class OrderItemData(ValueObject): sku: str = field(max_length=20) quantity: int = 1

class PlaceOrder(Command, part_of=Order): items: list[OrderItemData]

class OrderHandler(CommandHandler, part_of=Order): @handle(PlaceOrder) def place(self, command: PlaceOrder) -> str: items = [OrderItem.from_value_object(item) for item in command.items] order = Order(items=items) domain.repository_for(Order).add(order) return order.id

```

The `id` line is optional. It declares the identifier that Protean adds, so that a
type checker finds `order.id`.

[`from_value_object()`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_value_object) still builds an
entity from a value object.

### Differences between the old methods and the list calls

- **Adding a child twice**: `append` and `extend`
  [raise `IncorrectUsageError`](https://docs.proteanhq.com/dev/reference/fields/association-fields/#list-operations). Change the held
  child in place, or remove it first.
- **Removing a child the list does not hold**: `remove` raises `ValueError`.
  `remove_<field>()` ignored such a child.
- **Finding a child**: `next(...)` raises `StopIteration` when no child matches,
  and returns the first of several matches. `get_one_from_<field>()` raised
  `ObjectNotFoundError` and `TooManyObjectsError`.
- **Several changes**: Each list call runs the invariants. Wrap changes that pass
  only as a whole in `atomic_change(order)`.
- **A method of your own with one of these names**: Your `add_items()` now runs.
  In 0.18, the generated method replaced it.
- **An undeclared attribute whose name starts with `add_`, `remove_`,
  `get_one_from_` or `filter_`**: Assigning one, such as
  `self.filter_cache = {}`, raises `pydantic.ValidationError`, as it does for any
  other undeclared name. In 0.18, the assignment worked on every aggregate and
  entity. Declare a field, or a private attribute with Pydantic's `PrivateAttr`,
  such as `_filter_cache: dict = PrivateAttr(default_factory=dict)`.
- **An `@apply` method of an old event**: Rewrite `self.add_items(...)` as
  `self.items.append(...)` also when `items` is in `reserved`. During replay,
  [a reserved name ignores the new call](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification)
  and raises `AttributeError` for `self.add_items`.

---

## The `ValueObject` field is removed

Importing `ValueObject` from `protean.fields` raises `ImportError`. The name
`ValueObject` in `protean` is the base class of a value object.
[Annotate a field with the value object class](https://docs.proteanhq.com/dev/reference/fields/container-fields/#valueobject)
instead.

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#value-objects-children-and-references)
rewrites the declarations in a class body:

```

protean upgrade src/

```

Before:

```

# fragment

class Order(Aggregate): billing_address = ValueObject(Address, required=True) shipping_address = ValueObject(Address) stops = List(content_type=ValueObject(Address)) depots = ValueObjectList(content_type=ValueObject(Address)) address_book = Dict(value_type=ValueObject(Address))

```

After:

```

from protean import Aggregate, Domain, ValueObject from protean.fields import field

domain = Domain(name="Shop")

class Address(ValueObject): street: str = field(max_length=100) city: str = field(max_length=50)

class Order(Aggregate): billing_address: Address shipping_address: Address | None = None stops: list[Address] = field(default_factory=list) depots: list[Address] = field(default_factory=list) address_book: dict[str, Address] = field(default_factory=dict)

```

Change these uses by hand:

- **`ValueObjectList(content_type=ValueObject(Address))`**: Write
  `list[Address] = field(default_factory=list)`. The command lists this field as left
  unchanged. `ValueObjectList` now holds only plain values, such as `str`.
- **A `ValueObject(...)` call outside a class body**: Write the annotation on the
  field that uses the call.
- **The name `ValueObject` read without a call, as in `KIND = ValueObject`**: Use the
  value object class in its place. The command lists this line as left unchanged.
  Check each module with a star import, such as `from protean import *`, by hand,
  because the command can
  [leave the line out of the report](https://docs.proteanhq.com/dev/reference/cli/upgrade/#associations-and-references-left-unchanged).
- **An import that no code of the module uses**: Delete it. The command can leave an
  import that another module reads or that `__all__` lists, and does not report it.
- **A class named by its module path, such as `ValueObject("shop.addresses.Address")`**:
  Write the class name alone, as in `"Address | None"`. When two value objects have
  that name, import the class.

### Differences between the field and the annotation

- **Error text of a wrong value**: A value of another type, or `None` for a
  required field, [gives `Input should be an instance of Address`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form). On an aggregate, an
  entity or a projection, 0.18 gave `Value is not a valid type for this field.` for
  a wrong type and `is required` for `None`. Leaving out a required field of an
  aggregate or an entity still gives `is required`. A projection
  [now gives it too](#projections-require-their-required-value-objects).
- **Several failing `validators`**: The error holds
  [the message of the first one](https://docs.proteanhq.com/dev/reference/fields/arguments/#validators). In 0.18, it held the message of each validator that raised `ValidationError`.
- **`renamed_from` on a value object field of an entity**: The value object that Protean
  [builds from the entity](https://docs.proteanhq.com/dev/reference/compatibility/#value-objects-built-from-an-entity)
  drops it.
- **`to_dict()` of an unset field**: The result now
  [holds `None` under the field's name](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form).
  In 0.18, `to_dict()` of an aggregate or an entity left the name out.
- **A required value object that holds only `None`**: A saved `Address()`
  [loads as that `Address()`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form). In 0.18, it loaded as `None`, and the next save of an aggregate with
  `fact_events=True` stored a `null` for the field in the fact event. See
  [Read a fact event with a `null` value object](#read-a-fact-event-with-a-null-value-object).
- **A `default`**: It applies when the code leaves the argument out. See the
  [notes on `default`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#value-objects-children-and-references).

### Read a fact event with a `null` value object

A fact event from 0.18 can hold `null` for a required value object whose fields are all
optional. With `address: Address`, reading that event raises `DeserializationError`, and
`from_dict(..., rebuild=True)` raises `ValidationError` for the same data. Declare the
field to accept `None`, with no default:

```

class Shop(Aggregate, fact_events=True): name: str address: Address | None

```

Leaving the argument out still raises `is required`. The constructor accepts `None`, and
a saved `Address()` loads as `None`, as in 0.18.

### Convert a pickled `ValueObjectList` column on SQLite

Protean 0.18 stored `ValueObjectList(content_type=ValueObject(Address))` as a pickled
list on SQLite. A `list[Address]` field reads JSON, so loading a row with a pickled value
raises `UnicodeDecodeError`. A `List(content_type=ValueObject(Address))` field already
stored JSON and needs no change.

1. Stop every process that writes to the table.
2. Back up the database file.
3. Call this function with a connection to the file. It rewrites each pickled value of the
   `depots` column as JSON, and writes an empty list where the column is `NULL`:

```

import json import pickle import sqlite3

def convert_depots(connection: sqlite3.Connection) -> None: rows = connection.execute( "SELECT id, depots FROM "order" WHERE typeof(depots) = 'blob'" ).fetchall() for order_id, value in rows: connection.execute( 'UPDATE "order" SET depots = ? WHERE id = ?', (json.dumps(pickle.loads(value), default=str), order_id), ) connection.execute("UPDATE "order" SET depots = '[]' WHERE depots IS NULL") connection.commit()

```
4. Start the application on 0.19.

### Load a `ValueObjectList` field that was never set

Protean 0.18 stored no list for an unset `ValueObjectList` field. Loading that row into a
`list[Address]` field raises `ValidationError` with `Input should be a valid list`. The
SQLite steps above write an empty list there. On another database, declare the field as
`depots: list[Address] | None = None`. The field then loads as `None`, as in 0.18.

### Reindex a `ValueObjectList` field on Elasticsearch

Protean 0.18 mapped `ValueObjectList(content_type=ValueObject(Address))` to the
Elasticsearch type `nested`. A new index
[maps a `list[Address]` field dynamically](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping),
as an object. An index that 0.18 created keeps the `nested` type. It still loads and saves
records, and an `isnull` filter on the field treats every record as `None`, as in 0.18.

To make `depots__isnull` find the right records,
[recreate the index and reindex](#reindex-an-elasticsearch-index). Change your own
Elasticsearch `nested` queries on the field to plain queries at the same time, because
Elasticsearch refuses a `nested` query on an object field.

---

## The element decorators are removed

The class statement declares an element, and its class keywords give the options.
These older forms are removed:

| Old form | Error in 0.19 |
| --- | --- |
| An element decorator, such as `@domain.aggregate`, or a call such as `domain.aggregate(Order)` | `AttributeError` |
| `domain.register_database_model(...)` | `AttributeError` |
| An option on `register()`, such as `domain.register(Order, event_sourced=True)` | `TypeError` |
| An import of a `Base*` name of an element kind, such as `BaseAggregate` | `ImportError` |

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#what-the-rewrite-changes)
rewrites these forms and lists each
[form it leaves unchanged](https://docs.proteanhq.com/dev/reference/cli/upgrade/#forms-the-rewrite-leaves-unchanged).
It reads the source without importing it, so it runs on code that no longer loads:

```

protean upgrade src/

```

The command copies these old options to the class statement unchanged and does not report
them: `provider`, `database`, `stream_category`, `published`, `auto_add_id_field` and
`aggregate_cluster`. On the element kinds that the table of old options below lists for
them, the class statement raises `ConfigurationError`, so the rewritten module does not
load. Rename or delete each one as the table says before you run the code.

Before:

```

# fragment

@domain.aggregate(stream_category="orders") class Order: customer_name = String(max_length=50, required=True)

@domain.command(part_of=Order) class PlaceOrder: customer_name = String(max_length=50, required=True)

class OrderCommandHandler(BaseCommandHandler): @handle(PlaceOrder) def place_order(self, command: PlaceOrder) -> str: order = Order(customer_name=command.customer_name) current_domain.repository_for(Order).add(order) return order.id

domain.register(OrderCommandHandler, part_of=Order)

```

After:

```

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle from protean.fields import auto, field

domain = Domain(name="Shop")

class Order(Aggregate, stream_category="orders"): id: str = auto(identifier=True) customer_name: str = field(max_length=50)

class PlaceOrder(Command, part_of=Order): customer_name: str = field(max_length=50)

class OrderCommandHandler(CommandHandler, part_of=Order): @handle(PlaceOrder) def place_order(self, command: PlaceOrder) -> str: order = Order(customer_name=command.customer_name) current_domain.repository_for(Order).add(order) return order.id

```

The `id` line is optional. It declares the identifier that Protean adds, so that a
type checker finds `order.id`.

To change a listed form by hand:

1. Add the base class of the element kind as the last base, such as `Aggregate`.
   Import it from `protean`. The
   [element bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md) reference
   lists the base of each kind.
2. Move each option to the class statement as a class keyword. Rename, move or
   delete the options in the table after these steps.
3. Delete the decorator, or the options of the `register()` call.
4. Delete the whole `register()` call of these classes, because the call raises
   `IncorrectUsageError`:
   - A class with `abstract=True` in its class statement.
   - A class with `domain=domain` in its class statement.
   - A subclass of a class that has a domain.
   - A class whose `part_of`, `projector_for` or `event_type` is a class that has a
     domain, such as `class OrderCommandHandler(CommandHandler, part_of=Order):` where
     `Order` has `domain=domain`.
5. For any other class outside the domain's folder, do one of these. `domain.init()`
   [registers every class in the folder](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#by-folder).
   - Pass `domain=domain` as a class keyword, and delete the `register()` call.
   - Call `domain.register(Order)`.

| Old option | Element kind | Change |
| --- | --- | --- |
| `is_event_sourced` | Aggregate | Rename to `event_sourced` |
| `provider` | Aggregate, projection, subscriber | Rename to `database` |
| `database` | Repository, database model | Rename to `database_type` |
| `schema_name` | Aggregate, entity, projection | Move to a [database model](#stored-names-table-names-and-sql-indexes-move-to-a-database-model) |
| `provider`, `database` | Entity | Delete. The entity [takes the database of its aggregate](#an-entity-takes-no-database-option) |
| `stream_category` | Command handler | Delete. Protean takes the value from the handler's aggregate |
| `published` | Command | Delete |
| `auto_add_id_field` | Process manager | Delete |
| `aggregate_cluster` | Aggregate, entity, command, event | Delete |
| `internal`, `auto_generated` | Every kind | Delete |

The method decorators, such as `@handle`, `@apply` and `@invariant.post`, work as
before. So do the domain's enricher decorators, such as `@domain.event_enricher`.

### Differences between the decorator and the class statement

An element decorator, a call such as `domain.aggregate(Order)` and
`register_database_model()` rebuilt a class that did not inherit from the element base,
directly or through a parent class. The new class had the element base as its only base,
and its name left out the enclosing class. A class statement keeps the other bases and the
enclosing name. `register()` never rebuilt such a class: it raised `NotSupportedError`, as
it does in 0.19. `protean upgrade` reports neither difference, so check the classes that a
removed form rebuilt by hand:

- **A class with a mixin**: The element gains the mixin's methods and annotated fields. In
  `class Book(LabelMixin, Aggregate):`, a `label: str` on `LabelMixin` becomes a stored
  field that the constructor requires. The command also annotates old field calls on the
  mixin, such as `label = String()`, so the element gains those fields too. To keep the
  0.18 behaviour, remove the mixin from the bases. To keep the mixin, pass its required
  fields in each constructor call and add their columns to the table.
- **An event handler, projector, process manager or subscriber declared inside another
  class or a function**: Its qualified name gains the enclosing name, so `shop.H` becomes
  `shop.Outer.H`. Under the new name, the handler or subscriber
  [starts again from the first message](https://docs.proteanhq.com/dev/reference/server/subscription-types/#renamed-handler)
  and repeats its side effects. Set `__qualname__` to the old name before you start the
  0.19 server. The handler or subscriber then continues from the message where it stopped:

```

# fragment

class Outer: class H(EventHandler, part_of=Order): __qualname__ = "H"

```

---

## Replace a unique list or set field in an existing table

[A list or set field cannot be unique](#a-list-or-set-field-cannot-be-unique) in
0.19. An existing table keeps the `UNIQUE` constraint or the unique index on the
field's column until you migrate it.

- **New deployments**: Nothing to do.
- **`unique=True` removed, and the field kept**: Run
  `protean db migrate -m "drop the unique constraint"`, review the revision, and
  run `protean db upgrade`. The generated revision drops the constraint or the
  index, and the column keeps its values.
- **List replaced by a value object**: Copy the stored values before the upgrade
  drops the list's column, as
  [the steps below](#copy-the-list-into-a-value-object) show.
- **List or set replaced by one record per member**: Declare the new aggregate, as
  [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) shows, and remove the list
  or set field. Copy the stored members before the upgrade drops the old column, as
  [the last steps below](#copy-each-member-into-a-record-of-its-own) show.

A project with no `migrations/` folder runs `protean db init` first, as
[Adopt migrations on an existing database](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#adopt-migrations-on-an-existing-database)
shows.

### Copy the list into a value object

These steps replace `hours: list[int] = field(unique=True)` on a `Shift` aggregate
with `hours: Span = field(unique=True)`. `Span` is a value object with the required
fields `low: int` and `high: int`.

1. Find the rows whose list does not hold exactly two items, and correct each one.
   Leave no two rows with the same two items in the same order.
2. Run `protean db migrate -m "replace the unique list"`. The generated revision
   adds the new columns and drops the list's column in one step, which loses the
   stored values.
3. Edit `upgrade()` in the revision. Add each new column as nullable, copy the
   values, set `NOT NULL` on each column that the generated revision declares NOT
   NULL, drop the list's column, and add a unique constraint over the new columns:

```

# fragment

def upgrade() -> None: with op.batch_alter_table("shift") as batch_op: batch_op.add_column(sa.Column("hours_low", sa.Integer(), nullable=True)) batch_op.add_column(sa.Column("hours_high", sa.Integer(), nullable=True))

```
   shift = sa.table(
       "shift",
       sa.column("id"),
       sa.column("hours", sa.JSON),
       sa.column("hours_low"),
       sa.column("hours_high"),
   )
   connection = op.get_bind()
   for row in connection.execute(sa.select(shift.c.id, shift.c.hours)).all():
       if row.hours is not None:
           low, high = row.hours
           connection.execute(
               shift.update()
               .where(shift.c.id == row.id)
               .values(hours_low=low, hours_high=high)
           )

   naming = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}
   with op.batch_alter_table("shift", naming_convention=naming) as batch_op:
       batch_op.alter_column(
           "hours_low", existing_type=sa.Integer(), nullable=False
       )
       batch_op.alter_column(
           "hours_high", existing_type=sa.Integer(), nullable=False
       )
       batch_op.drop_constraint("shift_hours_key", type_="unique")
       batch_op.drop_column("hours")
       batch_op.create_unique_constraint(
           "shift_hours_low_hours_high_key", ["hours_low", "hours_high"]
       )
```

```

On PostgreSQL, a list that declares its item type is an array column. Write
`sa.column("hours", sa.ARRAY(sa.Integer()))` there in place of `sa.JSON`.

For an optional value object, such as `hours: Span | None`, leave out the two
`alter_column()` calls.

The block replaces only the operations on the `hours` columns and their unique
constraints. Keep every other operation in the generated `upgrade()`, such as a
change to the `id` column or to another table.
4. Run `protean db upgrade`.

### Copy each member into a record of its own

These steps replace `members: list[str] = field(unique=True)` on a `Team` aggregate
with the `Membership` aggregate that
[`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) shows.

1. Run `protean db migrate -m "one record per member"`. The generated revision
creates the `membership` table and then drops the `members` column, which loses
the stored values.
2. Edit `upgrade()` in the revision. After the `membership` table is created and
before the `members` column is dropped, insert one row for each distinct member:

```

# fragment

from uuid import uuid4

team = sa.table("team", sa.column("id"), sa.column("members", sa.JSON)) membership = sa.table( "membership", sa.column("id"), sa.column("team_id"), sa.column("user_id"), sa.column("\_version"), ) connection = op.get_bind() for row in connection.execute(sa.select(team.c.id, team.c.members)).all(): for member in set(row.members or []): connection.execute( membership.insert().values( id=str(uuid4()), team_id=row.id, user_id=member, \_version=0 ) )

```

On PostgreSQL, write `sa.column("members", sa.ARRAY(sa.String()))` in place of
`sa.JSON`.

The block generates the `id` for the default `identity_type`, `string`. With
`identity_type = "uuid"`, both `id` columns are UUID columns. Make these changes,
so that each `id` is stored in the form the repository looks up:

- In both tables, write
  `sa.column("id", protean.adapters.database.sqlalchemy.GUID())` in place of
  `sa.column("id")`. The generated revision already imports the module.
- Write `id=uuid4()` in place of `id=str(uuid4())`.
- Write `team_id=str(row.id)` in place of `team_id=row.id`.
- Run `protean db upgrade`.

---

## The type-named field functions are removed

`protean.fields` no longer exports the functions that name a type, the association
fields, `Field` or `FieldBase`. Importing one raises `ImportError`. The modules
`protean.fields.simple` and `protean.fields.containers` are gone too. Import `auto`
from `protean.fields`.

Declare each field with a type annotation. `field()` states its rules.
[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#field-declarations) rewrites the
declarations in a class body:

```

protean upgrade src/

````

The command rewrites every form in this table apart from `Field` and `FieldBase`:

| Before | After |
| --- | --- |
| `name = String(max_length=50, required=True)` | `name: str = field(max_length=50)` |
| `note = Text()` | `note: str | None = None` |
| `quantity = Integer()` | `quantity: int | None = None` |
| `weight = Float()` | `weight: float | None = None` |
| `price = Decimal(precision=10, scale=2)` | `price: decimal.Decimal | None = field(precision=10, scale=2, default=None)` |
| `paid = Boolean(default=False)` | `paid: bool = False` |
| `due = Date()` | `due: datetime.date | None = None` |
| `placed_at = DateTime()` | `placed_at: datetime.datetime | None = None` |
| `created_at = DateTime(auto_now_add=True)` | `created_at: datetime.datetime = timestamp(on="create")` |
| `updated_at = DateTime(auto_now=True)` | `updated_at: datetime.datetime = timestamp(on="save")` |
| `tags = List(content_type=String)` | `tags: list[str] = field(default_factory=list)` |
| `entries = List(pickled=True)` | `entries: list[Any] = field(default_factory=list)` |
| `details = Dict()` | `details: dict[str, Any] | list[Any] = field(default_factory=dict)` |
| `status = Status(OrderStatus, default=OrderStatus.DRAFT)` | `status: OrderStatus = OrderStatus.DRAFT` |
| `line_id = Auto(identifier=True)` | `line_id: str = auto(identifier=True)` |
| `external_id = Identifier()` | `external_id: str | None = None` |
| `lines = HasMany("OrderLine")` | `lines: list["OrderLine"] = field(default_factory=list)` |
| `invoice = HasOne("Invoice")` | `invoice: "Invoice | None" = None` |
| `order = Reference(Order)` on a child of `Order` | Deleted. `Order.lines` adds the link and the parent object to the child. |
| `customer = Reference(Customer)` | `customer_id: str | None = None` |
| `class Money(Field)` | [`field(converter=..., serializer=...)`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer) on an annotation of the value's own type |
| `isinstance(value, FieldBase)` | [`declared_fields()`](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md) from `protean.utils.reflection`, which returns the fields of an element |

`field()` takes no `auto_now` or `auto_now_add` argument. Passing one raises `TypeError`.

The IR drops both keys, and the v0.5.0 schema does not declare them. The entry of a
`timestamp()` field carries `timestamp`, with the value `"create"` or `"save"`. Update
each tool that reads `auto_now` or `auto_now_add` from the IR.

Change these uses by hand:

- **`Date(auto_now_add=True)` and `Date(auto_now=True)`**: The command writes
  `timestamp()`, which fits only a `datetime.datetime` annotation and raises
  `IncorrectUsageError` on a `datetime.date`. For `auto_now_add`, declare the field with
  `field(default_factory=...)`. For `auto_now`, set the date in the method that
  changes the aggregate.
- **`DateTime(auto_now=True)` on a command, an event or a value object**: The command
  writes `timestamp(on="save")`, which raises `IncorrectUsageError` there, because the
  object is never saved again. Write `timestamp(on="create")`.
- **A subclass of `Field`, and each use of `FieldBase`**: Write the form in the table.
  The command lists the import as `OLD_FIELD_IMPORT`, from `protean.fields` or from
  `protean.fields.base`. For a module that the file imports at its top level, it
  lists each use through the module, such as `fields.Field`.
- **Any other use of a removed name, such as `isinstance(value, HasMany)`**: Remove the
  use and the import. The command lists the import. For a module that the file imports
  at its top level, it lists each use through the module, such as `fields.HasMany`.
  Search for the uses that
  [the command does not list](https://docs.proteanhq.com/dev/reference/cli/upgrade/#limits-of-old_field_import),
  such as a use through a module that a function imports.
- **A field function outside a class body, such as `KEY = String(max_length=36)`**:
  Declare a [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) and annotate
  each field with it. The command lists the call as left unchanged.

---

## For adapter authors

These changes affect a custom database provider, DAO, event store, broker or cache, and the adapter conformance tests.

| What changed | Error or symptom | Fix |
| --- | --- | --- |
| **A custom cache adapter must define `capabilities`** | `Domain.init()` raises `ConfigurationError` for a cache adapter class that does not define the `capabilities` property. | Add a `capabilities` property that returns `CacheCapabilities.LOCAL` for an in-process cache or `CacheCapabilities.DISTRIBUTED` for a shared one. See [`BaseCache` is replaced by three cache protocols](#basecache-is-replaced-by-three-cache-protocols). |
| **An event store written outside Protean must define `capabilities`** | An event store that subclasses `EventStorePort` and does not define `capabilities` raises `ConfigurationError` naming `capabilities` at `domain.init()`. Creating an instance directly raises `TypeError`. | Define a `capabilities` property that returns the `EventStoreCapabilities` flags the store guarantees. See [What each event store guarantees](https://docs.proteanhq.com/dev/reference/adapters/eventstore/#what-each-event-store-guarantees). |
| **Adapter registries moved to `protean.infra`** | Importing `registry` from `protean.port.provider`, `protean.port.broker`, `protean.adapters.repository` or `protean.adapters.broker` raises `ImportError`. `EVENT_STORE_PROVIDERS` and `CACHE_PROVIDERS` are removed. An unknown name in `[event_store]` or `[caches.<name>]` raises `ConfigurationError` from `Domain.init()`. The unknown-name message reads the same on every port, such as `Unknown database provider 'x'. Available: memory, sqlite.` A database provider class that fails to import gives a message that begins `Failed to load database provider 'x'`. An adapter class with an unimplemented abstract member raises `ConfigurationError` from `Domain.init()` in place of `TypeError`. | Call `register()` on `databases` or `brokers` from `protean.infra`. Register an event store or cache through an entry point in the `protean.event_stores` or `protean.caches` group, as [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) shows. Update code that matches the old texts `Available providers:`, `Broker 'x' is not registered` or `Failed to load provider 'x'`. |
| **Capability flags choose the claim and bounded-delete paths** | The `DAO` service ignores a custom DAO's `_claim`, `_claim_candidates` and `_delete_top` and picks the path from the provider's flags. A flag declared for a DAO class that does not subclass its port raises `ConfigurationError`. The error comes at table registration for a SQL provider, and at the first use of a repository otherwise. | Rename each override to `claim`, `claim_candidates` or `delete_top`, add the `session` first argument, subclass its port and declare its flag, as [Declare capabilities](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#declare-capabilities) shows. A provider that declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` also overrides `claim_savepoint()` on its DAO class. A provider that subclasses `SADatabase` directly adds the flags its dialect provider declares. |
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
| **A provider's model class is typed as `DatabaseModelPort`** | mypy reports an incompatible override on a `dao_for()` typed with `type[DatabaseModel]`, `has no attribute` on a DAO that reads `meta_` through `self.database_model_cls`, and `[arg-type]` or `[union-attr]` on code that assumes an entity. | Annotate `model_cls` as `type[DatabaseModelPort]`. Declare the concrete model class on the DAO (`database_model_cls: type[MyModel]`). Type `from_entity()` as taking `Entity | Projection`, and narrow the result of `to_entity()` with `isinstance()`. |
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
| **The database conformance suite drops its capability markers** | The suite no longer uses the `atomic_transactions`, `raw_queries`, `schema_management`, `native_json` and `native_array` markers. It lives in `tests/conformance/database/`, and a test that needs capability flags names them with `requires` or `requires_any`. | A custom suite that `protean test test-adapter --test-dir` runs keeps its markers, because that path selects tests by marker until its removal in 0.21.0. When you move the suite off `--test-dir`, replace the markers with `requires` or `requires_any` and the capability flags. |
| **A custom database adapter keeps records with an unset field in a negated filter** | A custom database adapter that follows SQL's `NULL` logic leaves out a record with an unset field in `exclude()` and `~Q`, and in an `update()` or `delete()` on such a query. The conformance tests in `tests/conformance/database/test_negated_filters.py` fail for it. | Inside a negation, at every depth, make a comparison false when its field or its `F` field is unset. Add no check to `isnull` or to `exact` with `None`. Leave `None` out of an `in` list, and count an unknown result of `any` as false. [Write a database adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#what-does-the-adapter-implement) states the rule, and its [conformance suite](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#run-the-conformance-suite) checks it. |
| **A SQL lookup that matches `NULL` declares `null_safe`** | With a custom SQL lookup that matches a `NULL` column, such as one that renders `IS DISTINCT FROM`, `filter()` and `exclude()` both return the row that holds `NULL`. | Set `null_safe = True` on the lookup class. [Write a database adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#lookups-that-match-an-unset-field) shows the attribute. |
| **`NATIVE_CLAIM` with transactions needs a savepoint** | A custom provider that declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` raises `ConfigurationError` when its DAO class does not override `claim_savepoint()`. The error comes at table registration for a SQL provider, and at the first use of a repository otherwise. | Override `claim_savepoint(session)` on the DAO class to return a context manager that opens a savepoint and rolls it back when the block raises. When the database has no savepoints, stop declaring `NATIVE_CLAIM`, and the `DAO` service runs the portable claim. [Declare capabilities](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#declare-capabilities) describes the rule. |```
````
