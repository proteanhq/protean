# Stable surface

The [versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md) makes one promise:

**Code that runs warning-free on 1.N runs unmodified on 1.N+1.**

This page says what that promise applies to.

The surface is defined here rather than implied by what happens to be importable. How precisely depends on the area:

- **The Python import surface is enumerated name by name**: The [export index](#export-index) lists every export of `protean`, `protean.fields`, `protean.exceptions`, the six `protean.port.*` modules and `protean.infra` with its tier. A test checks that the table matches the shipped `__all__`. For these modules, a name absent from the index is Internal unless a bullet below names it.
- **The rest is defined by tier, and enumerated by its own reference page.** Documented `domain.toml` keys, documented CLI commands and exit codes, the public `protean.testing` DSL, and the public `protean.integrations.*` names are Stable. The reference page for each one holds its authoritative list, and this page does not repeat those lists. "Documented" is the test: a config key or CLI flag with a reference page is covered; one you found by reading the source is not.

So absence from the export index means "internal" only for the modules it covers. Everywhere else, the tier definitions below are what to reason with.

______________________________________________________________________

## The three tiers

**Stable.** From 1.0, the compatibility contract applies. These names, their signatures, and their documented behaviour change only through the deprecation process. In that process, at least two minor releases before the removal ship a `DeprecationWarning` that names the removal version. A minor release may remove a Stable name after it has gone through that process. A minor release may not break code that ran warning-free. A security fix may remove or change a Stable name sooner, in the release that carries the fix.

Before 1.0, a minor release may also change a Stable name, signature or documented behaviour without a deprecation period, as the [versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/#the-contract) states. A patch release may carry a defect fix that changes documented behaviour. Every deprecation still keeps the two-minor window.

**Provisional.** Usable, documented, and supported, but may change in a minor release with a changelog notice and no deprecation period. Before 1.0, a patch release may also carry a defect fix that changes its documented behaviour. These are extension points whose shape is still settling, mostly because the people using them (adapter authors, custom field authors) are few enough to coordinate with directly. A provisional name graduates to Stable once its contract has held across real third-party use.

**Internal.** No contract at all. May change or disappear in any release, including a patch. You may import Internal names, but Protean does not support that use. `protean check` will not warn you before an Internal name changes or disappears.

| Tier        | May change in a patch                                                                                                              | May change in a minor                                                             | Warned first                                                                                                  |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Stable      | From 1.0, only in a security fix. Before 1.0, also in a defect fix that changes documented behaviour, with a migration-guide entry | From 1.0, only through deprecation. Before 1.0, yes, with a migration-guide entry | From 1.0, yes, in at least two earlier minor releases, naming the removal version. Before 1.0, not guaranteed |
| Provisional | From 1.0, only in a security fix. Before 1.0, also in a defect fix that changes documented behaviour, with a migration-guide entry | Yes, with a changelog notice                                                      | Not guaranteed                                                                                                |
| Internal    | Yes                                                                                                                                | Yes                                                                               | No                                                                                                            |

______________________________________________________________________

## What is Stable

- **Top-level `protean` exports**: Everything in `protean.__all__`, listed in the index below.
- **The element bases and their class keywords**: `Aggregate`, `Entity`, `Event`, `Command`, and the rest, together with the documented class keywords each takes.
- **`protean.fields`**: The field factories, `field()`, `computed`, the association fields, and the `validators` module. Not every name in `protean.fields.__all__` is Stable: see the index.
- **`Custom`**: The factory that builds a field over a custom Python type from Pydantic validators and serializers. `field(converter=..., serializer=...)` also declares a field over such a type. The [custom fields reference](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md) covers both.
- **`protean.exceptions`**: Every exception and warning class.
- **`protean.testing`**: The public testing DSL.
- **`protean.integrations.*` public names**, including the FastAPI helpers and the pytest plugin's documented fixtures and options.
- **Documented `domain.toml` keys**: A key that appears in the [configuration reference](https://docs.proteanhq.com/dev/reference/configuration/index.md).
- **Documented CLI commands and their exit codes**: Scripts may depend on the exit code of `protean check` and of the other documented CLI commands.
- **The IR schema**, versioned independently by its own `ir_version`. The schema evolves under that version, not under Protean's.

## What is Provisional

- **The ports** in the `protean.port.*` modules, for third-party adapter authors: each Port protocol, its sub-protocols, its capability flag, the typed records that cross it, and the other names the export index lists for these modules, such as `LeaseLostError`. A provider implements `DatabasePort`, `EventStorePort`, `CachePort` or `BrokerPort`. An adapter's DAO class implements `DAOPort` and the `protean.port.dao` sub-protocols that match its provider's capability flags. Its lookup classes subclass `LookupPort`. The partitioning and stream retention methods are enumerated in [Broker partitioning](https://docs.proteanhq.com/dev/reference/adapters/broker/partitioning/index.md).
- **The services** in `protean.infra`: `EventStore`, `Broker`, `Cache`, `Database` and `DAO`, with the methods application code calls, as in `domain.event_store.append(...)` or `domain.brokers["default"].publish(...)`.
- **The containers, the registry and the records** in `protean.infra`: `Brokers`, `Caches` and `Databases`, `AdapterRegistry` with its four instances `databases`, `brokers`, `event_stores` and `caches`, the `verify` function, and the records and the `ViolationKind` enum the export index lists for `protean.infra`. An adapter's `register()` function calls one of the registry instances. Import these names from `protean.infra`. The export index does not cover its submodules.
- **`REQUIRED_LOOKUPS`** in `protean.port.dao`, the set of lookups every database adapter registers. It is a module constant, so `__all__` and the export index leave it out.
- **`Field`** as the base class for custom field types.
- **`FieldBase`**, the common ancestor of the field hierarchy.
- **`ResolvedField`**, the field-reflection API adapter authors read.
- **Observatory HTTP and JSON endpoints**: Useful for tooling, but the dashboard's payloads are shaped for the dashboard.
- **`protean.server` internals reached by operations tooling**, such as the health server's response bodies.

## What is Internal

- **Any underscore-prefixed name**, at any depth.
- **`protean.core.*` internals** that are not re-exported at the top level.
- **Helper functions and constants in `protean.port.*`** that the module's `__all__` leaves out, such as `parse_dlq_entry` and `DLQ_SUFFIX`. The framework's own modules and the built-in adapters use them.
- **Adapter implementation modules** under `protean.adapters.*`. Configure adapters through `domain.toml`; do not import them.
- **`Domain` plumbing accessors**: `registry`, `factory_for`, `fetch_element_cls_from_registry`, and the observability accessors. These exist for the framework's own wiring.
- **Direct `FieldSpec` instantiation**: `FieldSpec` is the declaration carrier the field factories build for you.
- **`ValueObjectList`**, an internal helper for value-object collections.

______________________________________________________________________

## Ratified conventions

These are settled decisions about the shape of the surface, recorded here so they are not mistaken for oversights.

**Element bases are exported from `protean` under their kind's name.** `protean` exports `Aggregate`, `Entity`, `Command` and the other element bases. A class statement such as `class Order(Aggregate)` declares an element. The [element bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md) reference lists every base.

**Boolean element options are bare predicates.** An option that answers yes or no is named as the predicate itself (`abstract`, `auto_add_id_field`), not `is_*` or `has_*`.

**All three field declaration styles are supported.** The plain type style, such as `placed_at: datetime`, is the documented default. A field function also works in the annotation position:

```
class Order(Aggregate):
    placed_at: DateTime(required=True)
```

Every style works under PEP 563 (`from __future__ import annotations`) for a field that a field function or `field()` declares. Protean evaluates each string annotation against the class's module and the class body. An association field such as `ValueObject(...)`, `HasOne(...)` or `HasMany(...)` stays a string in the annotation position under this import, and Pydantic raises `PydanticSchemaGenerationError`. Assign an association field, as in `address = ValueObject(Address)`, in such a module.

______________________________________________________________________

## Export index

The normative list **for the Python import surface**. Every name exported by `protean`, `protean.fields`, `protean.exceptions`, `protean.port.event_store`, `protean.port.broker`, `protean.port.cache`, `protean.port.database`, `protean.port.dao`, `protean.port.health` and `protean.infra`, with its tier. A test asserts that this table matches the shipped `__all__` declarations exactly, in both directions. As a result, a new export cannot ship until this table gives it a tier, and a row cannot remain once its export is gone.

This index does not cover `domain.toml` keys, CLI commands, `protean.testing`, or `protean.integrations.*`; see their own reference pages for those.

| Export                        | Module                     | Tier        |
| ----------------------------- | -------------------------- | ----------- |
| `Aggregate`                   | `protean`                  | Stable      |
| `ApplicationService`          | `protean`                  | Stable      |
| `Command`                     | `protean`                  | Stable      |
| `CommandHandler`              | `protean`                  | Stable      |
| `DatabaseModel`               | `protean`                  | Stable      |
| `Domain`                      | `protean`                  | Stable      |
| `DomainService`               | `protean`                  | Stable      |
| `Engine`                      | `protean`                  | Stable      |
| `Entity`                      | `protean`                  | Stable      |
| `Event`                       | `protean`                  | Stable      |
| `EventHandler`                | `protean`                  | Stable      |
| `EventSourcedRepository`      | `protean`                  | Stable      |
| `F`                           | `protean`                  | Stable      |
| `Index`                       | `protean`                  | Stable      |
| `Priority`                    | `protean`                  | Stable      |
| `ProcessManager`              | `protean`                  | Stable      |
| `Projection`                  | `protean`                  | Stable      |
| `Projector`                   | `protean`                  | Stable      |
| `Q`                           | `protean`                  | Stable      |
| `Query`                       | `protean`                  | Stable      |
| `QueryHandler`                | `protean`                  | Stable      |
| `QuerySet`                    | `protean`                  | Stable      |
| `ReadOnlyQuerySet`            | `protean`                  | Stable      |
| `ReadView`                    | `protean`                  | Stable      |
| `Record`                      | `protean`                  | Stable      |
| `Repository`                  | `protean`                  | Stable      |
| `Subscriber`                  | `protean`                  | Stable      |
| `UnitOfWork`                  | `protean`                  | Stable      |
| `Upcaster`                    | `protean`                  | Stable      |
| `ValueObject`                 | `protean`                  | Stable      |
| `apply`                       | `protean`                  | Stable      |
| `atomic_change`               | `protean`                  | Stable      |
| `current_domain`              | `protean`                  | Stable      |
| `current_priority`            | `protean`                  | Stable      |
| `current_uow`                 | `protean`                  | Stable      |
| `g`                           | `protean`                  | Stable      |
| `get_version`                 | `protean`                  | Stable      |
| `handle`                      | `protean`                  | Stable      |
| `has_domain_context`          | `protean`                  | Stable      |
| `invariant`                   | `protean`                  | Stable      |
| `on`                          | `protean`                  | Stable      |
| `processing_priority`         | `protean`                  | Stable      |
| `read`                        | `protean`                  | Stable      |
| `use_case`                    | `protean`                  | Stable      |
| `value_object_from_entity`    | `protean`                  | Stable      |
| `Auto`                        | `protean.fields`           | Stable      |
| `Boolean`                     | `protean.fields`           | Stable      |
| `Custom`                      | `protean.fields`           | Stable      |
| `Date`                        | `protean.fields`           | Stable      |
| `DateTime`                    | `protean.fields`           | Stable      |
| `Decimal`                     | `protean.fields`           | Stable      |
| `Dict`                        | `protean.fields`           | Stable      |
| `Field`                       | `protean.fields`           | Provisional |
| `FieldBase`                   | `protean.fields`           | Provisional |
| `FieldSpec`                   | `protean.fields`           | Internal    |
| `Float`                       | `protean.fields`           | Stable      |
| `HasMany`                     | `protean.fields`           | Stable      |
| `HasOne`                      | `protean.fields`           | Stable      |
| `Identifier`                  | `protean.fields`           | Stable      |
| `Integer`                     | `protean.fields`           | Stable      |
| `List`                        | `protean.fields`           | Stable      |
| `Reference`                   | `protean.fields`           | Stable      |
| `ResolvedField`               | `protean.fields`           | Provisional |
| `Status`                      | `protean.fields`           | Stable      |
| `String`                      | `protean.fields`           | Stable      |
| `Text`                        | `protean.fields`           | Stable      |
| `ValueObject`                 | `protean.fields`           | Stable      |
| `ValueObjectFromEntity`       | `protean.fields`           | Stable      |
| `ValueObjectList`             | `protean.fields`           | Internal    |
| `auto`                        | `protean.fields`           | Stable      |
| `computed`                    | `protean.fields`           | Stable      |
| `field`                       | `protean.fields`           | Stable      |
| `timestamp`                   | `protean.fields`           | Stable      |
| `validators`                  | `protean.fields`           | Stable      |
| `CommandExpiredError`         | `protean.exceptions`       | Stable      |
| `ConfigurationError`          | `protean.exceptions`       | Stable      |
| `DatabaseError`               | `protean.exceptions`       | Stable      |
| `DeserializationError`        | `protean.exceptions`       | Stable      |
| `DuplicateCommandError`       | `protean.exceptions`       | Stable      |
| `ExpectedVersionError`        | `protean.exceptions`       | Stable      |
| `IncorrectUsageError`         | `protean.exceptions`       | Stable      |
| `InsufficientDataError`       | `protean.exceptions`       | Stable      |
| `InvalidDataError`            | `protean.exceptions`       | Stable      |
| `InvalidOperationError`       | `protean.exceptions`       | Stable      |
| `InvalidStateError`           | `protean.exceptions`       | Stable      |
| `NoDomainException`           | `protean.exceptions`       | Stable      |
| `NotSupportedError`           | `protean.exceptions`       | Stable      |
| `ObjectNotFoundError`         | `protean.exceptions`       | Stable      |
| `ProteanDeprecationWarning`   | `protean.exceptions`       | Stable      |
| `ProteanException`            | `protean.exceptions`       | Stable      |
| `ProteanExceptionWithMessage` | `protean.exceptions`       | Stable      |
| `SendError`                   | `protean.exceptions`       | Stable      |
| `TooManyObjectsError`         | `protean.exceptions`       | Stable      |
| `TransactionError`            | `protean.exceptions`       | Stable      |
| `ValidationError`             | `protean.exceptions`       | Stable      |
| `EventStoreCapabilities`      | `protean.port.event_store` | Provisional |
| `EventStoreHealth`            | `protean.port.event_store` | Provisional |
| `EventStorePort`              | `protean.port.event_store` | Provisional |
| `RawMessage`                  | `protean.port.event_store` | Provisional |
| `BlockingReadPort`            | `protean.port.broker`      | Provisional |
| `BrokerCapabilities`          | `protean.port.broker`      | Provisional |
| `BrokerHealth`                | `protean.port.broker`      | Provisional |
| `BrokerMessage`               | `protean.port.broker`      | Provisional |
| `BrokerPort`                  | `protean.port.broker`      | Provisional |
| `ConsumerGroupInfo`           | `protean.port.broker`      | Provisional |
| `ConsumerInfo`                | `protean.port.broker`      | Provisional |
| `DeadLetterQueuePort`         | `protean.port.broker`      | Provisional |
| `DLQEntry`                    | `protean.port.broker`      | Provisional |
| `LeaseLostError`              | `protean.port.broker`      | Provisional |
| `PartitioningPort`            | `protean.port.broker`      | Provisional |
| `StreamRetentionPort`         | `protean.port.broker`      | Provisional |
| `CacheCapabilities`           | `protean.port.cache`       | Provisional |
| `CacheEntry`                  | `protean.port.cache`       | Provisional |
| `CacheHealth`                 | `protean.port.cache`       | Provisional |
| `CachePatternPort`            | `protean.port.cache`       | Provisional |
| `CachePort`                   | `protean.port.cache`       | Provisional |
| `CacheTTLPort`                | `protean.port.cache`       | Provisional |
| `DatabaseCapabilities`        | `protean.port.database`    | Provisional |
| `DatabaseHealth`              | `protean.port.database`    | Provisional |
| `DatabaseModelPort`           | `protean.port.database`    | Provisional |
| `DatabasePort`                | `protean.port.database`    | Provisional |
| `RawQueryDatabasePort`        | `protean.port.database`    | Provisional |
| `SchemaMigrationDatabasePort` | `protean.port.database`    | Provisional |
| `SchemaMigrator`              | `protean.port.database`    | Provisional |
| `SessionProtocol`             | `protean.port.database`    | Provisional |
| `BoundedDeletePort`           | `protean.port.dao`         | Provisional |
| `ClaimCandidatesPort`         | `protean.port.dao`         | Provisional |
| `DAOPort`                     | `protean.port.dao`         | Provisional |
| `HoldBack`                    | `protean.port.dao`         | Provisional |
| `InsertIfAbsentPort`          | `protean.port.dao`         | Provisional |
| `LookupPort`                  | `protean.port.dao`         | Provisional |
| `NativeClaimPort`             | `protean.port.dao`         | Provisional |
| `RawQueryDAOPort`             | `protean.port.dao`         | Provisional |
| `PoolStats`                   | `protean.port.health`      | Provisional |
| `AdapterRegistry`             | `protean.infra`            | Provisional |
| `Broker`                      | `protean.infra`            | Provisional |
| `Brokers`                     | `protean.infra`            | Provisional |
| `brokers`                     | `protean.infra`            | Provisional |
| `Cache`                       | `protean.infra`            | Provisional |
| `Caches`                      | `protean.infra`            | Provisional |
| `caches`                      | `protean.infra`            | Provisional |
| `CausationNode`               | `protean.infra`            | Provisional |
| `DAO`                         | `protean.infra`            | Provisional |
| `Database`                    | `protean.infra`            | Provisional |
| `Databases`                   | `protean.infra`            | Provisional |
| `databases`                   | `protean.infra`            | Provisional |
| `event_stores`                | `protean.infra`            | Provisional |
| `EventStore`                  | `protean.infra`            | Provisional |
| `IntegrityReport`             | `protean.infra`            | Provisional |
| `IntegrityViolation`          | `protean.infra`            | Provisional |
| `verify`                      | `protean.infra`            | Provisional |
| `ViolationKind`               | `protean.infra`            | Provisional |

______________________________________________________________________

## Related reading

- [Versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md): What the tiers promise, and how to enforce it in CI.
- [Consistency & delivery guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md): The behavioural contract, which is itself part of the Stable surface.
- [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md): The documented `domain.toml` keys.
