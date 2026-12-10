# Decorators

!!! abstract "Applies to: DDD · CQRS · Event Sourcing"

A decorator on the `Domain` instance registers a domain element. The
decorator configures the element, wires it into the domain registry, and
accepts **options** that control its runtime behavior. A class statement on
the element's base class does the same, as
[Class statements](#class-statements) shows.

Options are passed as keyword arguments:

```python
--8<-- "reference/domain-elements/element-decorators/001.py:options"
```

All options are accessible at runtime via `element.meta_`. Each section below
links to the Meta Options table of the element's base class in the API
reference, which lists the options the decorator accepts.

---

## Class statements

Each element kind also has a base class in the `protean` module. A class
statement on that base declares the same element as the decorator. The
decorator's options become class keywords, and `domain=` names the domain:

```python
--8<-- "reference/domain-elements/element-decorators/004.py:class_statement"
```

| Base class | Decorator |
|------------|-----------|
| `Aggregate` | `Domain.aggregate` |
| `Entity` | `Domain.entity` |
| `ValueObject` | `Domain.value_object` |
| `DomainService` | `Domain.domain_service` |
| `Command` | `Domain.command` |
| `Event` | `Domain.event` |
| `Query` | `Domain.query` |
| `CommandHandler` | `Domain.command_handler` |
| `EventHandler` | `Domain.event_handler` |
| `QueryHandler` | `Domain.query_handler` |
| `ApplicationService` | `Domain.application_service` |
| `Projection` | `Domain.projection` |
| `Projector` | `Domain.projector` |
| `ProcessManager` | `Domain.process_manager` |
| `Subscriber` | `Domain.subscriber` |
| `Repository` | `Domain.repository` |
| `DatabaseModel` | `Domain.database_model` |
| `Upcaster` | `Domain.upcaster` |
| `EventSourcedRepository` | none, use `Domain.register` |

Every kind takes `domain`, `abstract` and `deprecated` as class keywords. Each
kind also takes the options in the Meta Options table that its section below
links to, with three exceptions:

- An aggregate takes `event_sourced` in place of the deprecated
  `is_event_sourced`.
- A command handler refuses `stream_category`. Protean derives it from the
  aggregate.
- `EventSourcedRepository` has no section. It takes `part_of` and
  `suppress_checks`.

A class statement registers the class when Python runs it. The domain comes
from `domain=`, from a base class, or from each class that `part_of`,
`projector_for` or `event_type` names. A class named as a string passes no
domain. A base class or a named class passes its domain on only when its own
class statement got one. When two of these name different domains, the class
statement raises `IncorrectUsageError`. A class with no domain registers when
you call `domain.register(cls)`, with the class keywords it was declared with.

A subclass takes no class keywords from its base classes. A subclass of an
event declared with `part_of=Order` restates `part_of`. A subclass with no class
keywords raises `IncorrectUsageError` when its base class names `part_of`,
`projector_for` or `event_type` and the subclass gets a domain.

A decorator, or `domain.register(cls)` with options, keeps the class keywords
of a class statement and adds its own options. An option that gives a class
keyword another value raises `ConfigurationError`. A domain other than the one
the class statement gave raises `IncorrectUsageError`.

`abstract=True` marks a base for other classes. `abstract` takes `True` or
`False`. A class statement with `abstract=True` registers nothing and adds no
`id` field. `domain.register(cls)` with no options raises `IncorrectUsageError`
for an abstract class.

A class statement raises `ConfigurationError` for these keywords and attributes:

- a keyword its kind does not take. The message names the closest keyword when
  one is close.
- an option the framework sets, such as `aggregate_cluster`.
- a Pydantic setting, such as `frozen` or `extra`. For an immutable element,
  declare a `ValueObject`.
- a `meta_` attribute in the class body that holds no `Options` object, or
  that comes with class keywords. Protean sets `meta_`.

An inner `class Meta:` raises `ConfigurationError`, on a class statement and on
a decorated class.

mypy and pyright report an unknown class keyword, and a keyword value of the
wrong type, on handlers, services, repositories, database models, subscribers
and upcasters. On aggregates, entities, value objects, commands, events,
queries, projections and process managers, only mypy with the Protean plugin
reports them. These bases declare a typed `__init_subclass__` for type
checkers. Pydantic's metaclass on these bases takes any keyword in its
`__new__`, and pyright reads that signature first. mypy checks class keywords
only on a class whose metaclass is `type` or `ABCMeta`. The
[type-checking reference](../type-checking/index.md#class-keywords) lists what
each checker reports. Protean checks every keyword when the class statement
runs.

---

## Options every element accepts

### `suppress_checks`

Silences named [fitness-function](../../guides/architecture-fitness-functions.md)
diagnostics for one element. Every decorator on this page accepts it; the
default is `()`.

```python
--8<-- "reference/domain-elements/element-decorators/002.py:suppress_checks"
```

Suppress the narrowest thing that works: one code on one element. It applies to
that element only, so it cannot quietly disable a rule across the domain the way
a config-level suppression can. Use `suppress_checks` when a rule is wrong
about *this* element, and leave the rule on when it is only inconvenient.
`protean check` reports what is suppressed, so a suppression is a claim you are
making in public.

You set config-wide suppressions with the `[lint].suppressions` key
in [configuration](../configuration/index.md).

### `deprecated`

Marks the element deprecated, and the IR records it. Every decorator on this
page accepts it. The value is a `since` version string, such as `"0.20"`, or a
dict with a `since` version and an optional `removal` version:
`{"since": "0.20", "removal": "0.22"}`. Registration raises
`ConfigurationError` when the dict has no `since`, or when a version is not a
string.

---

## Domain Model

### `Domain.aggregate`

The root entity of a consistency boundary. Aggregates encapsulate business
logic, enforce invariants, and own the transaction lifecycle.

Options: [`BaseAggregate`][protean.core.aggregate.BaseAggregate].

Boolean element options are bare predicates (`event_sourced`, `fact_events`,
`abstract`), not `is_`-prefixed.

!!! warning "Deprecated: `is_event_sourced`"
    `is_event_sourced` is a deprecated alias for `event_sourced`.
    `is_event_sourced` still works, but it emits a `RemovedInProtean019Warning`
    and `protean check` reports it as a `DEPRECATED_OPTION` diagnostic. Protean
    will remove `is_event_sourced` in v0.19.0. If both are supplied,
    `event_sourced` wins.

Guide: [Aggregates](../../guides/domain-definition/aggregates.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

### `Domain.entity`

An object with identity that is part of an aggregate. Entities are always
accessed through their parent aggregate and cannot exist independently.

Options: [`BaseEntity`][protean.core.entity.BaseEntity].

Guide: [Entities](../../guides/domain-definition/entities.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

### `Domain.value_object`

An immutable object defined entirely by its attributes, with no identity.
Two instances with the same attributes are equal.

Options: [`BaseValueObject`][protean.core.value_object.BaseValueObject].

Guide: [Value Objects](../../guides/domain-definition/value-objects.md)

### `Domain.domain_service`

Stateless business logic that spans multiple aggregates. Domain services
encapsulate cross-aggregate rules and run invariants for validation.

Options: [`BaseDomainService`][protean.core.domain_service.BaseDomainService].

Guide: [Domain Services](../../guides/domain-behavior/domain-services.md)

---

## Messages

### `Domain.command`

An immutable DTO representing an intent to change aggregate state. Named
with imperative verbs (`PlaceOrder`, `RegisterUser`).

Options: [`BaseCommand`][protean.core.command.BaseCommand].

!!! warning "Deprecated: `published` on commands"
    `published` describes an event's place in the bounded context's published
    language, and means nothing on a command. Passing it emits a
    `DeprecationWarning`; drop it.

Guide: [Commands](../../guides/change-state/commands.md)

### `Domain.event`

An immutable fact representing a state change that has occurred. Named in
past tense (`OrderPlaced`, `CustomerRegistered`).

Options: [`BaseEvent`][protean.core.event.BaseEvent].

The schema version can be declared **either** with the `version=` decorator
option **or** with a `__version__` class attribute (both default to `1`):

```python
--8<-- "reference/domain-elements/element-decorators/003.py:version"
```

Guide: [Events](../../guides/domain-definition/events.md) ·
Reference: [Compatibility](../compatibility/index.md)

### `Domain.query`

An immutable read intent targeting a projection. The read-side counterpart of
commands.

Options: [`BaseQuery`][protean.core.query.BaseQuery].

Guide: [Projections,
Query](../../guides/consume-state/projections.md#querying-projections)

---

## Handlers

### `Domain.command_handler`

Receives commands and orchestrates aggregate state changes. Uses
`@handle(CommandClass)` to route commands to handler methods.

Options: [`BaseCommandHandler`][protean.core.command_handler.BaseCommandHandler].

Guide: [Command Handlers](../../guides/change-state/command-handlers.md)

### `Domain.event_handler`

Reacts to domain events and orchestrates side effects. Uses
`@handle(EventClass)` to route events to handler methods. `@handle("$any")`
routes every event on the handler's stream to a single catch-all method, under
both synchronous and asynchronous processing.

Options: [`BaseEventHandler`][protean.core.event_handler.BaseEventHandler].

Guide: [Event Handlers](../../guides/consume-state/event-handlers.md) ·
[Sequential processing](../server/sequential-by.md)

### `Domain.query_handler`

Processes queries and returns results from projections. Uses
`@read(QueryClass)` to route queries to handler methods. Unlike `@handle`,
`@read` does not wrap execution in a Unit of Work.

Options: [`BaseQueryHandler`][protean.core.query_handler.BaseQueryHandler].

Guide: [Query Handlers](../../guides/consume-state/query-handlers.md)

### `Domain.application_service`

Orchestrates use cases by coordinating aggregates, repositories, and domain
services. Uses `@use_case` for automatic Unit of Work wrapping.

Options: [`BaseApplicationService`][protean.core.application_service.BaseApplicationService].

Guide: [Application Services](../../guides/change-state/application-services.md)

---

## Read Models

### `Domain.projection`

A denormalized, query-optimized read model used on the read side of CQRS.
Projections take simple field types and `ValueObject` fields. Association
fields (`Reference`, `HasOne`, `HasMany`) are not allowed.

Options: [`BaseProjection`][protean.core.projection.BaseProjection].

Guide: [Projections](../../guides/consume-state/projections.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

### `Domain.projector`

Maintains projections by reacting to domain events. Uses
`@handle(EventClass)` to process events. Unlike event handlers, projectors
explicitly target a projection and can listen to multiple stream categories.

Options: [`BaseProjector`][protean.core.projector.BaseProjector].

Guide: [Projectors](../../guides/consume-state/projectors.md) ·
[Sequential processing](../server/sequential-by.md)

### `Domain.process_manager`

A long-running coordinator that reacts to events across multiple aggregates,
maintaining its own state to orchestrate multi-step workflows.

Options: [`BaseProcessManager`][protean.core.process_manager.BaseProcessManager].

Guide: [Process Managers](../../guides/consume-state/process-managers.md)

---

## External Integration

### `Domain.subscriber`

Consumes messages from external message brokers. Subscribers act as an
anti-corruption layer, translating external payloads into domain operations.

Options: [`BaseSubscriber`][protean.core.subscriber.BaseSubscriber].

Guide: [Subscribers](../../guides/consume-state/subscribers.md)

---

## Persistence

### `Domain.repository`

Persistence abstraction for aggregates. Protean provides a default
repository automatically; custom repositories add domain-specific queries.

Options: [`BaseRepository`][protean.core.repository.BaseRepository].

Guide: [Repositories](../../guides/change-state/repositories.md)

### `Domain.database_model`

Maps a domain element to a specific database schema. Used to customize how
aggregates, entities or projections are stored.

Options: [`BaseDatabaseModel`][protean.core.database_model.BaseDatabaseModel].
