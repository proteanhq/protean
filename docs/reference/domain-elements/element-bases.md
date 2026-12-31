# Element Bases

!!! abstract "Applies to: DDD · CQRS · Event Sourcing"

Each element kind has a base class in the `protean` module. A class statement
on that base declares the element. **Class keywords** on the class statement
set the element's options:

```python
--8<-- "reference/domain-elements/element-bases/001/domain.py:options"
```

All options are accessible at runtime via `element.meta_`. The
`event_sourced` keyword is stored as `meta_.is_event_sourced`. Each section below,
except `EventSourcedRepository`, links to the API reference of the element's
base class, which describes each option.

---

## Bases and their class keywords

| Base | Class keywords |
|------|----------------|
| [`Aggregate`](#aggregate) | `auto_add_id_field`, `fact_events`, `indexes`, `database`, `stream_category`, `limit`, `reserved`, `event_sourced` |
| [`Entity`](#entity) | `auto_add_id_field`, `indexes`, `part_of`, `limit` |
| [`ValueObject`](#value-object) | `part_of` |
| [`DomainService`](#domain-service) | `part_of` |
| [`Command`](#command) | `part_of`, `version`, `superseded_by`, `lenient` |
| [`Event`](#event) | `part_of`, `published`, `version`, `superseded_by`, `lenient` |
| [`Query`](#query) | `part_of` |
| [`CommandHandler`](#command-handler) | `part_of`, `timeout`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config` |
| [`EventHandler`](#event-handler) | `part_of`, `source_stream`, `stream_category`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config` |
| [`QueryHandler`](#query-handler) | `part_of` |
| [`ApplicationService`](#application-service) | `part_of` |
| [`Projection`](#projection) | `cache`, `externally_populated`, `indexes`, `order_by`, `database`, `limit` |
| [`Projector`](#projector) | `projector_for`, `aggregates`, `stream_categories`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config`, `idempotent` |
| [`ProcessManager`](#process-manager) | `stream_category`, `stream_categories`, `aggregates`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config` |
| [`Subscriber`](#subscriber) | `broker`, `stream`, `idempotent`, `database` |
| [`Repository`](#repository) | `database_type`, `part_of` |
| [`EventSourcedRepository`](#event-sourced-repository) | `part_of` |
| [`DatabaseModel`](#database-model) | `database_type`, `indexes`, `part_of`, `schema_name` |
| [`Upcaster`](#upcaster) | `event_type`, `from_version`, `to_version` |

Each base also takes the keywords in
[Class keywords every kind takes](#class-keywords-every-kind-takes).

---

## Class keywords every kind takes { #class-keywords-every-kind-takes }

Every base takes `domain`, `abstract` and `deprecated`. Every base except
`Upcaster` takes `suppress_checks`.

### `domain`

Names the domain the class registers in. The value is a `Domain` object.
[How a class gets its domain](#how-a-class-gets-its-domain) lists the other
ways a class gets one.

### `abstract`

`abstract=True` marks a base for other classes. `abstract` takes `True` or
`False`. A class statement with `abstract=True` registers in no domain and adds
no `id` field. `domain.register(cls)` raises `IncorrectUsageError` for an
abstract class.

### `suppress_checks`

Silences named [fitness-function](../../guides/architecture-fitness-functions.md)
diagnostics for one element. The default is `()`.

```python
--8<-- "reference/domain-elements/element-bases/002/domain.py:suppress_checks"
```

Suppress the narrowest thing that works: one code on one element. It applies to
that element only, so it cannot quietly disable a rule across the domain the way
a config-level suppression can. Use `suppress_checks` when a rule is wrong
about *this* element, and leave the rule on when it is only inconvenient.

You set config-wide suppressions with the `[lint].suppressions` key
in [configuration](../configuration/index.md).

### `deprecated`

Marks the element deprecated, and the IR records it. The value is a `since`
version string, such as `"0.20"`, or a dict with a `since` version and an
optional `removal` version: `{"since": "0.20", "removal": "0.22"}`.
The class statement raises `ConfigurationError` when the dict has no `since`,
or when a version is not a string.

---

## How a class gets its domain

A class registers in a domain in one of these ways:

1. **The domain's folder:** `domain.init()` registers each class declared in a
   module under the folder of the domain file. An application declares its
   classes this way.
2. **`domain=`:** a class statement with `domain=` registers the class when
   Python runs it.
3. **A class it names:** a class takes the domain of its base class, and of
   each class that `part_of`, `projector_for` or `event_type` names. A class
   named as a string passes no domain. A base class or a named class passes its
   domain on only when its own class statement got one, by `domain=` or by
   this rule. A class that `init()` or `register()` registered passes no domain
   on. The [folder rules](../../guides/compose-a-domain/register-elements.md#by-folder)
   still refuse a class in a domain's folder whose base class or named class
   another live domain registered, unless that class is a value object or an
   event.
4. **`domain.register(cls)`:** registers a class declared outside the domain's
   folder, such as a class in a library's tests. Pass `register()` the class
   alone, and keep its options on the class statement.

```python
--8<-- "reference/domain-elements/element-bases/004/domain.py:class_statement"
```

When two of these name different domains, the class statement raises
`IncorrectUsageError`. A concrete class that gets no domain from `domain=`,
a base class or a class it names raises `IncorrectUsageError` when its
statement runs in the domain's folder after `domain.init()`, because `init()`
has already assigned the folder's classes. Declare element classes at module level.

A subclass's `meta_` takes no class keywords from its base classes. A subclass
of an event declared with `part_of=Order` restates `part_of`. A subclass whose
only class keyword is `domain`, or that has none, raises `IncorrectUsageError`
when its base class names `part_of`, `projector_for` or `event_type` and the
subclass gets a domain. One exception: the class statement of a concrete
event or command declared with `version=` sets `__version__`, so a subclass
inherits that version, and its type string ends in the same `.v<N>`. The
class statement of an abstract class leaves `version=` unapplied and
unchecked, so a subclass inherits the `__version__` the abstract class
declares or inherits, which is 1 by default.

---

## Errors at class creation { #errors-at-class-creation }

A class statement raises `ConfigurationError` for these keywords and attributes:

- a keyword its kind does not take. The message names the closest keyword when
  one is close.
- an option the framework sets, such as `aggregate_cluster`, or
  `stream_category` on a `CommandHandler`. Protean derives a command handler's
  stream category from its aggregate.
- `schema_name` on an `Aggregate`, `Entity` or `Projection`. Set it on the
  element's `DatabaseModel`.
- a Pydantic setting, such as `frozen` or `extra`. For an immutable element,
  declare a `ValueObject`.
- a `meta_` attribute in the class body that is not an `Options` object, or
  that comes with class keywords. Protean sets `meta_`.
- an inner `class Meta:`.
- an `abstract` value that is not `True` or `False`.
- a `domain` value that is not a `Domain` object.

A class statement raises `IncorrectUsageError` when:

- two sources give the class different domains.
- a subclass with no class keywords other than `domain` gets a domain, and
  its base class names `part_of`, `projector_for` or `event_type`.
- it declares a concrete class that gets no domain from `domain=`, a base
  class or a class it names, and it runs in the domain's folder after
  `domain.init()`.
- a concrete event or command has a `version` keyword other than `None`
  that is not a positive integer.
- a concrete event or command has a `version` keyword other than `None`
  and declares a `__version__` class attribute.

A class that gets a domain raises `IncorrectUsageError` when it lacks the
link its kind needs, such as `part_of` on an `Entity` or a `CommandHandler`,
`projector_for` on a `Projector`, `stream` on a `Subscriber` or `event_type` on
an `Upcaster`. An `Aggregate`, a `ValueObject` and a `ProcessManager` need no
link.

mypy and pyright report an unknown class keyword, and a keyword value of the
wrong type, on handlers, services, repositories, database models, subscribers
and upcasters. On aggregates, entities, value objects, commands, events,
queries, projections and process managers, only mypy with the Protean plugin
reports them. These bases declare a typed `__init_subclass__` for type
checkers. The metaclass of these bases takes any keyword in its
`__new__`, and pyright reads that signature first. mypy checks class keywords
only on a class whose metaclass is `type` or `ABCMeta`. The
[type-checking reference](../type-checking/index.md#class-keywords) lists what
each checker reports. Protean checks every keyword when the class statement
runs.

---

## Domain Model

### `Aggregate` { #aggregate }

The root entity of a consistency boundary. Aggregates encapsulate business
logic, enforce invariants, and own the transaction lifecycle.

Options: [`Aggregate`][protean.Aggregate].

Boolean element options are bare predicates (`event_sourced`, `fact_events`,
`abstract`). None of them takes an `is_` prefix.

!!! note "Removed: `is_event_sourced`"
    0.19.0 removed the `is_event_sourced` alias. Passing `is_event_sourced`
    raises `ConfigurationError`, so use `event_sourced`. See
    [Migrating to 0.19](../../guides/migration/v0-19.md#apis-deprecated-for-removal-in-0190-are-removed).

Guide: [Aggregates](../../guides/domain-definition/aggregates.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

#### Errors { #aggregate-errors }

| Exception | When it occurs |
|---|---|
| `ValidationError` | A field check fails when you create or change the aggregate, such as a missing required field or a value over `max_length`. `messages` on the exception maps each field name to a list of errors. |
| `ValidationError` | An `@invariant.post` or `@invariant.pre` check raises it. |
| `NotSupportedError` | Your code creates an instance of an abstract aggregate. |
| `ConfigurationError` | The aggregate raises an event whose `part_of` names another aggregate. |
| `IncorrectUsageError` | A field names another aggregate. Store the identity of that aggregate in a field instead. |
| `IncorrectUsageError` | An event-sourced aggregate raises or replays an event with no matching `@apply` handler. |
| `IncorrectUsageError` | An event-sourced aggregate, or one of its entities, declares `unique=True` on a field other than the identifier. |
| `IncorrectUsageError` | An event-sourced aggregate, or one of its entities, declares `Index(..., unique=True)`. `domain.init()` raises it. |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a field that can hold a dict, or names one as a key in `Index(..., unique=True)`. `domain.init()` raises it. See [`unique`](../fields/arguments.md#unique). |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. `domain.init()` raises it. See [`unique`](../fields/arguments.md#unique). |

### `Entity` { #entity }

An object with identity that is part of an aggregate. Entities are always
accessed through their parent aggregate and cannot exist independently.

Options: [`Entity`][protean.Entity].

Guide: [Entities](../../guides/domain-definition/entities.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

#### Errors { #entity-errors }

| Exception | When it occurs |
|---|---|
| `IncorrectUsageError` | `part_of` is a class that is neither an aggregate nor an entity. |
| `ConfigurationError` | `part_of` is a string that names no aggregate or entity of the domain. `domain.init()` raises it. |
| `NotSupportedError` | Your code creates an instance of an abstract entity. |
| `ValidationError` | A field check fails when you create the entity, such as a missing required field. `messages` on the exception maps each field name to a list of errors. |
| `ValidationError` | An `@invariant.post` check on the entity fails when the entity joins its aggregate, or on a later change in that aggregate. |
| `ConfigurationError` | The entity raises an event whose `part_of` names another aggregate. |

### `ValueObject` { #value-object }

An immutable object defined entirely by its attributes, with no identity.
Two instances with the same attributes are equal.

Options: [`ValueObject`][protean.ValueObject].

The `protean.fields.ValueObject` field embeds a value object in another
element. A module that imports both names imports the field under another
name, such as `ValueObjectField`.

Guide: [Value Objects](../../guides/domain-definition/value-objects.md)

#### Errors { #value-object-errors }

| Exception | When it occurs |
|---|---|
| `ValidationError` | A field check fails when you create the value object, such as a missing required field or an invalid format. `messages` on the exception maps each field name to a list of errors. |
| `NotSupportedError` | Your code creates an instance of an abstract value object. |
| `ValidationError` | An `@invariant.post` check raises it, such as "balance cannot be negative for USD". |
| `IncorrectUsageError` | Your code assigns a value to a field after creation, or changes a list, dict or set in the value object in place. Use `replace()` instead. |
| `IncorrectUsageError` | `replace()` gets a field name that the value object does not have. |
| `IncorrectUsageError` | A field declares `unique=True` or `identifier=True`. A value object has no identity. |
| `IncorrectUsageError` | A field names an entity or an aggregate. Declare a value object with the fields it needs, and use it as the type. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`. |

### `DomainService` { #domain-service }

Stateless business logic that spans multiple aggregates. Domain services
encapsulate cross-aggregate rules and run invariants for validation.

Options: [`DomainService`][protean.DomainService].

Guide: [Domain Services](../../guides/domain-behavior/domain-services.md)

---

## Messages

### `Command` { #command }

An immutable DTO representing an intent to change aggregate state. Named
with imperative verbs (`PlaceOrder`, `RegisterUser`).

Options: [`Command`][protean.Command].

!!! warning "Removed: `published` on commands"
    `published` describes an event's place in the bounded context's published
    language, and means nothing on a command. Protean 0.19.0 removed the
    option. Passing it raises `ConfigurationError`.

Guide: [Commands](../../guides/change-state/commands.md)

### `Event` { #event }

An immutable fact representing a state change that has occurred. Named in
past tense (`OrderPlaced`, `CustomerRegistered`).

Options: [`Event`][protean.Event].

The schema version can be declared **either** with the `version=` class
keyword **or** with a `__version__` class attribute (both default to `1`):

```python
--8<-- "reference/domain-elements/element-bases/003/domain.py:version"
```

Guide: [Events](../../guides/domain-definition/events.md) ·
Reference: [Compatibility](../compatibility/index.md)

#### Errors { #event-errors }

| Exception | When it occurs |
|---|---|
| `ValidationError` | A required field is missing or a field value is invalid when you create the event. |
| `IncorrectUsageError` | Your code assigns a value to a field after creation, or changes a list, dict or set in the event in place. |
| `NotSupportedError` | Your code creates an instance of an event declared with `abstract=True`. Create a concrete subclass instead. |
| `IncorrectUsageError` | A concrete event has no `part_of`. |
| `IncorrectUsageError` | `part_of` is a class that is neither an aggregate nor a process manager, such as an entity. |
| `ConfigurationError` | `part_of` is a string that names no aggregate or process manager of the domain. `domain.init()` raises it. |
| `ConfigurationError` | An aggregate that the event's `part_of` does not name raises the event. |
| `IncorrectUsageError` | A field names an entity or an aggregate. Use a value object as the type. |

### `Query` { #query }

An immutable read intent targeting a projection. The read-side counterpart of
commands.

Options: [`Query`][protean.Query].

Guide: [Projections,
Query](../../guides/consume-state/projections.md#querying-projections)

---

## Handlers

### `CommandHandler` { #command-handler }

Receives commands and orchestrates aggregate state changes. Uses
`@handle(CommandClass)` to route commands to handler methods.

Options: [`CommandHandler`][protean.CommandHandler].

Guide: [Command Handlers](../../guides/change-state/command-handlers.md)

### `EventHandler` { #event-handler }

Reacts to domain events and orchestrates side effects. Uses
`@handle(EventClass)` to route events to handler methods. `@handle("$any")`
routes every event on the handler's stream to a single catch-all method, under
both synchronous and asynchronous processing.

Options: [`EventHandler`][protean.EventHandler].

Guide: [Event Handlers](../../guides/consume-state/event-handlers.md) ·
[Sequential processing](../server/sequential-by.md)

### `QueryHandler` { #query-handler }

Processes queries and returns results from projections. Uses
`@read(QueryClass)` to route queries to handler methods. Unlike `@handle`,
`@read` does not wrap execution in a Unit of Work.

Options: [`QueryHandler`][protean.QueryHandler].

Guide: [Query Handlers](../../guides/consume-state/query-handlers.md)

### `ApplicationService` { #application-service }

Orchestrates use cases by coordinating aggregates, repositories, and domain
services. Uses `@use_case` for automatic Unit of Work wrapping.

Options: [`ApplicationService`][protean.ApplicationService].

Guide: [Application Services](../../guides/change-state/application-services.md)

---

## Read Models

### `Projection` { #projection }

A denormalized, query-optimized read model used on the read side of CQRS.
Projections take simple field types and value object fields. They refuse
fields that hold an entity or an aggregate.

Options: [`Projection`][protean.Projection].

Guide: [Projections](../../guides/consume-state/projections.md) ·
[Declaring Indexes](../../guides/domain-definition/indexes.md)

### `Projector` { #projector }

Maintains projections by reacting to domain events. Uses
`@handle(EventClass)` to process events. Unlike event handlers, projectors
explicitly target a projection and can listen to multiple stream categories.

Options: [`Projector`][protean.Projector].

Guide: [Projectors](../../guides/consume-state/projectors.md) ·
[Sequential processing](../server/sequential-by.md)

### `ProcessManager` { #process-manager }

A long-running coordinator that reacts to events across multiple aggregates,
maintaining its own state to orchestrate multi-step workflows.

Options: [`ProcessManager`][protean.ProcessManager].

Guide: [Process Managers](../../guides/consume-state/process-managers.md)

---

## External Integration

### `Subscriber` { #subscriber }

Consumes messages from external message brokers. Subscribers act as an
anti-corruption layer, translating external payloads into domain operations.

Options: [`Subscriber`][protean.Subscriber].

Guide: [Subscribers](../../guides/consume-state/subscribers.md)

---

## Persistence

### `Repository` { #repository }

Persistence abstraction for aggregates. Protean provides a default
repository automatically. A custom repository adds domain-specific queries.

Options: [`Repository`][protean.Repository].

Guide: [Repositories](../../guides/change-state/repositories.md)

### `EventSourcedRepository` { #event-sourced-repository }

Persistence abstraction for an event-sourced aggregate. It loads the aggregate
from its event stream. `add()` hands the aggregate's events to the Unit of
Work, which appends them to the event store on commit. `part_of` names an
event-sourced aggregate.

Guide: [Repositories](../../guides/change-state/repositories.md)

### `DatabaseModel` { #database-model }

Maps a domain element to a specific database schema. Used to customize how
aggregates, entities or projections are stored.

Options: [`DatabaseModel`][protean.DatabaseModel].

Guide: [Database Models](../../guides/change-state/database-models.md)

---

## Schema Evolution

### `Upcaster` { #upcaster }

Transforms a stored event from one schema version to the next, so handlers
receive the current version. `event_type` names the event, and `from_version`
and `to_version` name the two versions.

Options: [`Upcaster`][protean.Upcaster].

Guide: [Event Upcasting](../../guides/consume-state/event-upcasting.md)
