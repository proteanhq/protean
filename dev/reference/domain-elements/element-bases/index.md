# Element Bases

Applies to: DDD · CQRS · Event Sourcing

Each element kind has a base class in the `protean` module. A class statement on that base declares the element. **Class keywords** on the class statement set the element's options:

```
class User(Aggregate, limit=50, fact_events=True):
    name: str
```

All options are accessible at runtime via `element.meta_`. The `event_sourced` keyword is stored as `meta_.is_event_sourced`. Each section below, except `EventSourcedRepository`, links to the API reference of the element's base class, which describes each option.

______________________________________________________________________

## Bases and their class keywords

| Base                                                  | Class keywords                                                                                                                                                                                  |
| ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`Aggregate`](#aggregate)                             | `auto_add_id_field`, `fact_events`, `indexes`, `database`, `stream_category`, `limit`, `reserved`, `event_sourced`                                                                              |
| [`Entity`](#entity)                                   | `auto_add_id_field`, `indexes`, `part_of`, `limit`                                                                                                                                              |
| [`ValueObject`](#value-object)                        | `part_of`                                                                                                                                                                                       |
| [`DomainService`](#domain-service)                    | `part_of`                                                                                                                                                                                       |
| [`Command`](#command)                                 | `part_of`, `version`, `superseded_by`, `lenient`                                                                                                                                                |
| [`Event`](#event)                                     | `part_of`, `published`, `version`, `superseded_by`, `lenient`                                                                                                                                   |
| [`Query`](#query)                                     | `part_of`                                                                                                                                                                                       |
| [`CommandHandler`](#command-handler)                  | `part_of`, `timeout`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config`                                             |
| [`EventHandler`](#event-handler)                      | `part_of`, `source_stream`, `stream_category`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config`                    |
| [`QueryHandler`](#query-handler)                      | `part_of`                                                                                                                                                                                       |
| [`ApplicationService`](#application-service)          | `part_of`                                                                                                                                                                                       |
| [`Projection`](#projection)                           | `cache`, `externally_populated`, `indexes`, `order_by`, `database`, `limit`                                                                                                                     |
| [`Projector`](#projector)                             | `projector_for`, `aggregates`, `stream_categories`, `retries`, `backoff`, `retry_exceptions`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config`, `idempotent` |
| [`ProcessManager`](#process-manager)                  | `stream_category`, `stream_categories`, `aggregates`, `sequential_by`, `subscription_type`, `subscription_profile`, `subscription_config`                                                       |
| [`Subscriber`](#subscriber)                           | `broker`, `stream`, `idempotent`, `database`                                                                                                                                                    |
| [`Repository`](#repository)                           | `database_type`, `part_of`                                                                                                                                                                      |
| [`EventSourcedRepository`](#event-sourced-repository) | `part_of`                                                                                                                                                                                       |
| [`DatabaseModel`](#database-model)                    | `database_type`, `indexes`, `part_of`, `schema_name`                                                                                                                                            |
| [`Upcaster`](#upcaster)                               | `event_type`, `from_version`, `to_version`                                                                                                                                                      |

Each base also takes the keywords in [Class keywords every kind takes](#class-keywords-every-kind-takes).

______________________________________________________________________

## Class keywords every kind takes

Every base takes `domain`, `abstract` and `deprecated`. Every base except `Upcaster` takes `suppress_checks`.

### `domain`

Names the domain the class registers in. The value is a `Domain` object. [How a class gets its domain](#how-a-class-gets-its-domain) lists the other ways a class gets one.

### `abstract`

`abstract=True` marks a base for other classes. `abstract` takes `True` or `False`. A class statement with `abstract=True` registers in no domain and adds no `id` field. `domain.register(cls)` raises `IncorrectUsageError` for an abstract class.

### `suppress_checks`

Silences named [fitness-function](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/index.md) diagnostics for one element. The default is `()`.

```
class Order(Aggregate, suppress_checks=("AGGREGATE_NO_INVARIANTS",)): ...
```

Suppress the narrowest thing that works: one code on one element. It applies to that element only, so it cannot quietly disable a rule across the domain the way a config-level suppression can. Use `suppress_checks` when a rule is wrong about *this* element, and leave the rule on when it is only inconvenient.

You set config-wide suppressions with the `[lint].suppressions` key in [configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md).

### `deprecated`

Marks the element deprecated, and the IR records it. The value is a `since` version string, such as `"0.20"`, or a dict with a `since` version and an optional `removal` version: `{"since": "0.20", "removal": "0.22"}`. The class statement raises `ConfigurationError` when the dict has no `since`, or when a version is not a string.

______________________________________________________________________

## How a class gets its domain

A class registers in a domain in one of these ways:

1. **The domain's folder:** `domain.init()` registers each class declared in a module under the folder of the domain file. An application declares its classes this way.
1. **`domain=`:** a class statement with `domain=` registers the class when Python runs it.
1. **A class it names:** a class takes the domain of its base class, and of each class that `part_of`, `projector_for` or `event_type` names. A class named as a string passes no domain. A base class or a named class passes its domain on only when its own class statement got one, by `domain=` or by this rule. A class that `init()` or `register()` registered passes no domain on. The [folder rules](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#by-folder) still refuse a class in a domain's folder whose base class or named class another live domain registered, unless that class is a value object or an event.
1. **`domain.register(cls)`:** registers a class declared outside the domain's folder, such as a class in a library's tests. Pass `register()` the class alone, and keep its options on the class statement.

```
class User(Aggregate, limit=50, fact_events=True):
    name: str
    addresses: list["Address"] = field(default_factory=list)


class Address(Entity, part_of=User):
    city: str | None = None
```

When two of these name different domains, the class statement raises `IncorrectUsageError`. A concrete class that gets no domain from `domain=`, a base class or a class it names raises `IncorrectUsageError` when its statement runs in the domain's folder after `domain.init()`, because `init()` has already assigned the folder's classes. Declare element classes at module level.

A subclass's `meta_` takes no class keywords from its base classes. A subclass of an event declared with `part_of=Order` restates `part_of`. A subclass whose only class keyword is `domain`, or that has none, raises `IncorrectUsageError` when its base class names `part_of`, `projector_for` or `event_type` and the subclass gets a domain. One exception: the class statement of a concrete event or command declared with `version=` sets `__version__`, so a subclass inherits that version, and its type string ends in the same `.v<N>`. The class statement of an abstract class leaves `version=` unapplied and unchecked, so a subclass inherits the `__version__` the abstract class declares or inherits, which is 1 by default.

### Skipped folders

`domain.init()` imports the modules in the domain's folder and in its subfolders at every depth. It skips these folders:

- `__pycache__`, and a folder whose name starts with a dot
- a folder that holds `pyvenv.cfg`
- a symlinked folder
- a migrations folder, which holds `alembic.ini` or `script.py.mako`
- a subfolder that holds `domain.toml`, `.domain.toml` or `pyproject.toml`, which starts the folder of another domain

A file in this list counts only when the process can search the folder that holds it.

`domain.init()` raises `PermissionError` when the process cannot list or search the domain's folder, or a subfolder that it does not skip. The error names the folder whose permissions to correct. The process needs read and execute permission on the domain's folder and on each such subfolder. It needs execute permission on every folder above them. For a subfolder that holds no domain code, there are two other fixes:

- Move the subfolder out of the domain folder.
- Start the name of the subfolder with a dot.

One of the listed files can be a link whose target the process cannot reach. `domain.init()` raises `PermissionError` for such a link when nothing else in the list makes it skip the subfolder that holds the link. The error names the link. The same fixes apply, and the permissions to correct are those on the path to the target.

### Reloaded modules

When a module of the domain is reloaded in one process, `domain.init()` leaves out the classes of the earlier load and emits a `RuntimeWarning` that names the reloaded modules. It raises `IncorrectUsageError` in these cases:

- The domain that calls `init()` holds a class from an earlier load.
- A module in the folder that was not reloaded refers to a class from an earlier load, or holds the closed earlier domain.
- A module in the folder that was not reloaded holds a module from the earlier load, and that module holds such a class or the closed earlier domain.

The [registration guide](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/#reloading-a-domains-modules) shows how to reload every module of a domain.

______________________________________________________________________

## Errors at class creation

A class statement raises `ConfigurationError` for these keywords and attributes:

- a keyword its kind does not take. The message names the closest keyword when one is close.
- an option the framework sets, such as `aggregate_cluster`, or `stream_category` on a `CommandHandler`. Protean derives a command handler's stream category from its aggregate.
- `schema_name` on an `Aggregate`, `Entity` or `Projection`. Set it on the element's `DatabaseModel`.
- a Pydantic setting, such as `frozen` or `extra`. For an immutable element, declare a `ValueObject`.
- a `meta_` attribute in the class body that is not an `Options` object, or that comes with class keywords. Protean sets `meta_`.
- an inner `class Meta:`.
- an `abstract` value that is not `True` or `False`.
- a `domain` value that is not a `Domain` object.

A class statement raises `IncorrectUsageError` when:

- two sources give the class different domains.
- a subclass with no class keywords other than `domain` gets a domain, and its base class names `part_of`, `projector_for` or `event_type`.
- it declares a concrete class that gets no domain from `domain=`, a base class or a class it names, and it runs in the domain's folder after `domain.init()`.
- a command, event, query or projection declares or inherits an `@invariant` method. Put a rule on its data in field constraints and validators.
- a concrete event or command has a `version` keyword other than `None` that is not a positive integer.
- a concrete event or command has a `version` keyword other than `None` and declares a `__version__` class attribute.

A class that gets a domain raises `IncorrectUsageError` when it lacks the link its kind needs, such as `part_of` on an `Entity` or a `CommandHandler`, `projector_for` on a `Projector`, `stream` on a `Subscriber` or `event_type` on an `Upcaster`. An `Aggregate`, a `ValueObject` and a `ProcessManager` need no link.

A class whose `part_of` names the wrong kind of element, such as an entity with a value object as `part_of`, raises `IncorrectUsageError` when it registers. The message names the kinds that `part_of` accepts. An entity whose `part_of` names an abstract aggregate raises too. On a `DomainService`, Protean checks only that `part_of` has two or more entries. `domain.init()` raises `ConfigurationError` in these cases:

- A string in `part_of` names the wrong kind of element. The error reports the reference as unresolved and lists no accepted kinds.
- A chain of entities loops back on itself. A chain must end at an aggregate.

`part_of` accepts these kinds:

| Element                                                               | `part_of`                               |
| --------------------------------------------------------------------- | --------------------------------------- |
| `ValueObject`, `ApplicationService`, `CommandHandler`, `EventHandler` | An aggregate                            |
| `Repository`                                                          | An aggregate that is not event-sourced  |
| `EventSourcedRepository`                                              | An event-sourced aggregate              |
| `Command`, `Event`                                                    | An aggregate or a process manager       |
| `Entity`                                                              | An aggregate or an entity               |
| `DatabaseModel`                                                       | An aggregate, an entity or a projection |
| `Query`, `QueryHandler`                                               | A projection                            |

mypy and pyright report an unknown class keyword, and a keyword value of the wrong type, on handlers, services, repositories, database models, subscribers and upcasters. On aggregates, entities, value objects, commands, events, queries, projections and process managers, only mypy with the Protean plugin reports them. These bases declare a typed `__init_subclass__` for type checkers. The metaclass of these bases takes any keyword in its `__new__`, and pyright reads that signature first. mypy checks class keywords only on a class whose metaclass is `type` or `ABCMeta`. The [type-checking reference](https://docs.proteanhq.com/dev/reference/type-checking/#class-keywords) lists what each checker reports. Protean checks every keyword when the class statement runs.

______________________________________________________________________

## Invariants

Aggregates, entities, value objects and domain services declare rules as `@invariant.pre` and `@invariant.post` methods. The [invariants guide](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md) shows how to write them.

### Inherited invariants

A subclass inherits every invariant of its parents. An `@invariant.pre` or `@invariant.post` method with the name of an inherited invariant replaces it and runs under its own stage. A value object runs only `post` invariants, so a `pre` method in a value object subclass removes the inherited rule.

Protean checks the invariants of a class as it registers the class. It raises `IncorrectUsageError` when a plain method has the name of an inherited invariant, and when an `@invariant` method is wrapped in `@classmethod` or `@staticmethod`. A value object that is never registered raises the same error when it is first instantiated. The message for a plain method names both classes:

```
IncorrectUsageError: `WholesaleOrder.total_within_limit` shadows the invariant `total_within_limit` of `Order` with a plain method. Mark `total_within_limit` with `@invariant.pre` or `@invariant.post` to replace the inherited invariant.
```

### Invariants of an entity before it joins

Until an entity first joins an aggregate, a change to it runs its field checks and the checks of its `transitions`. Its invariants wait:

- The `post` invariants first run when the entity joins, through the constructor of the aggregate, a list call or an assignment.
- The `pre` invariants first run before the next change to the aggregate.

The `ValidationError` has the class of the aggregate as its `location`, and the message keeps the key that the invariant raised. An entity held by another entity waits until the outermost entity joins the aggregate.

### Failed writes

When an assignment or a list call fails a check, Protean restores the aggregate and its child entities. It undoes the change itself and these changes:

- What a `pre` invariant changed for that write, including a field it deleted.
- What a `post` invariant changed during a failed list call or a failed assignment to a child entity field.

Protean also discards the events raised on the aggregate during the failed write. The events stay when a `post` invariant saved the aggregate in that write and the save was not rolled back before the write failed.

Two other writes are undone the same way:

- **An `atomic_change` block**: When a check at the end of the block fails, Protean undoes the changes made in the block, those to child entities included. It discards the events raised in the block.
- **`raise_()` on an event-sourced aggregate**: When an invariant fails after the `@apply` handler, Protean undoes the handler's field changes and leaves the event out of `_events`.

Protean also undoes the changes when an invariant raises an error other than `ValidationError`.

Protean does not restore a change that an invariant made in one of these ways:

- An invariant changed another aggregate.
- A `pre` invariant changed the aggregate, or raised an event on it, when an `atomic_change` block started.
- During a write to a field that holds no child entity, a `post` invariant changed a child entity, or changed another list, dict or set field in place.
- During an assignment to a field of a child entity, a `post` invariant changed the aggregate or another child entity.

______________________________________________________________________

## Domain Model

### `Aggregate`

The root entity of a consistency boundary. Aggregates encapsulate business logic, enforce invariants, and own the transaction lifecycle.

Options: Aggregate.

Boolean element options are bare predicates (`event_sourced`, `fact_events`, `abstract`). None of them takes an `is_` prefix.

Protean adds the domain's name as a prefix to each aggregate's `stream_category`, also when the value contains `::`. In a domain named `ecommerce`, an aggregate with `stream_category="billing::invoice"` writes to `ecommerce::billing::invoice`.

Removed: `is_event_sourced`

0.19.0 removed the `is_event_sourced` alias. Passing `is_event_sourced` raises `ConfigurationError`, so use `event_sourced`. See [Migrating to 0.19](https://docs.proteanhq.com/dev/guides/migration/v0-19/#apis-deprecated-for-removal-in-0190-are-removed).

An event-sourced aggregate and its entities change only in an `@apply` method of the aggregate. Outside one, these raise `IncorrectUsageError`:

- assigning or deleting a field
- an in-place change to a list, dict or set field
- a call that adds or removes a child on a child list
- `model_copy(update=...)`

This check runs before the identifier, `frozen` and `transitions` checks. A method that sets a field and then raises an event raises at the assignment. [`ES_STATE_CHANGED_OUTSIDE_APPLY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-state-changed-outside-apply) lists the writes that `protean check` reports.

A rebuild of an event-sourced aggregate starts each field with one of these values, and then applies the events:

| Field                                                                                           | Starting value                                                                                         |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Identifier                                                                                      | `None`, even with a constant default                                                                   |
| Field with a constant default                                                                   | That default                                                                                           |
| Field with `default_factory=list`, `set` or `dict`                                              | An empty collection                                                                                    |
| [`timestamp()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp) field | No value, so reading it raises `IncorrectUsageError`. The first event sets it to the time of the event |
| Any other field                                                                                 | `None`. Protean does not call its factory                                                              |

After the last event, Protean runs every field check and every `post` invariant once, on the aggregate and its child entities. A field that refuses `None` and still holds `None` raises `ValidationError` keyed by the field.

`raise_()` makes the same checks at the first event of a new aggregate, on the state that the event gives a blank aggregate. When a check fails, `raise_()` raises its error and Protean saves no event. In the `@apply` method of the first event, the identifier reads as `None` until the method assigns it. When the aggregate already holds other values, such as an identifier passed to its constructor, Protean runs that method twice, first on a blank aggregate.

Guide: [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) · [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)

#### Errors

| Exception             | When it occurs                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | A field check fails when you create or change the aggregate, such as a missing required field or a value over `max_length`. `messages` on the exception maps each field name to a list of errors.                                                                                                                                                                                                                                     |
| `ValidationError`     | An `@invariant.post` or `@invariant.pre` check raises it.                                                                                                                                                                                                                                                                                                                                                                             |
| `NotSupportedError`   | Your code creates an instance of an abstract aggregate.                                                                                                                                                                                                                                                                                                                                                                               |
| `ConfigurationError`  | The aggregate raises an event whose `part_of` names another aggregate.                                                                                                                                                                                                                                                                                                                                                                |
| `IncorrectUsageError` | A field names another aggregate. Store the identity of that aggregate in a field instead.                                                                                                                                                                                                                                                                                                                                             |
| `IncorrectUsageError` | An event-sourced aggregate raises or replays an event with no matching `@apply` handler.                                                                                                                                                                                                                                                                                                                                              |
| `ValidationError`     | The first event of an event-sourced aggregate leaves a field that refuses `None` unset, or its state breaks a field check or a `post` invariant. `raise_()` raises it.                                                                                                                                                                                                                                                                |
| `IncorrectUsageError` | `reserved` holds a value that is not a string, an empty name, a name that starts with `_`, a name that is not a valid Python identifier, or the name of a declared field. See [Evolution-aware classification](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification).                                                                                                                               |
| `IncorrectUsageError` | An event-sourced aggregate, or one of its entities, declares `unique=True` on a field other than the identifier.                                                                                                                                                                                                                                                                                                                      |
| `IncorrectUsageError` | An event-sourced aggregate, or one of its entities, declares `Index(..., unique=True)`. `domain.init()` raises it.                                                                                                                                                                                                                                                                                                                    |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a field that can hold a dict, a list or a set, or names one as a key in `Index(..., unique=True)`. `domain.init()` raises it. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique).                                                                                                                                              |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. `domain.init()` raises it. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). |

### `Entity`

An object with identity that is part of an aggregate. Entities are always accessed through their parent aggregate and cannot exist independently.

Options: Entity.

Guide: [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md) · [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)

#### Errors

| Exception             | When it occurs                                                                                                                                          |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | `part_of` is a class that is neither an aggregate nor an entity.                                                                                        |
| `ConfigurationError`  | `part_of` is a string that names no aggregate or entity of the domain. `domain.init()` raises it.                                                       |
| `NotSupportedError`   | Your code creates an instance of an abstract entity.                                                                                                    |
| `ValidationError`     | A field check fails when you create the entity, such as a missing required field. `messages` on the exception maps each field name to a list of errors. |
| `ValidationError`     | An `@invariant.post` check on the entity fails when the entity joins its aggregate, or on a later change in that aggregate.                             |
| `ConfigurationError`  | The entity raises an event whose `part_of` names another aggregate.                                                                                     |

### `ValueObject`

An immutable object defined entirely by its attributes, with no identity. Two instances of one class are equal when their field values are equal, so a value object that holds `Decimal("9.99")` equals one that holds `Decimal("9.9900")`. Equal instances have the same hash. Instances of different classes are not equal, and a subclass counts as a different class.

Options: ValueObject.

To embed a value object in another element, annotate a field with its class, as in `address: Address`.

Guide: [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md)

#### Errors

| Exception             | When it occurs                                                                                                                                                                                                |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | A field check fails when you create the value object, such as a missing required field or an invalid format. `messages` on the exception maps each field name to a list of errors.                            |
| `NotSupportedError`   | Your code creates an instance of an abstract value object.                                                                                                                                                    |
| `ValidationError`     | An `@invariant.post` check raises it, such as "balance cannot be negative for USD".                                                                                                                           |
| `IncorrectUsageError` | Your code assigns a value to a field after creation, or changes a list, dict or set in the value object in place. Use `replace()` instead.                                                                    |
| `IncorrectUsageError` | `replace()` gets a field name that the value object does not have.                                                                                                                                            |
| `IncorrectUsageError` | A field declares `unique=True` or `identifier=True`. A value object has no identity.                                                                                                                          |
| `IncorrectUsageError` | A field names an entity or an aggregate. Declare a value object with the fields it needs, and use it as the type. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`. |

### `DomainService`

Stateless business logic that spans multiple aggregates. Domain services encapsulate cross-aggregate rules and run invariants for validation.

Options: DomainService.

Guide: [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md)

______________________________________________________________________

## Messages

Two commands or two events are equal when they have the same class, message id (`_metadata.headers.id`) and payload. `hash()` raises on a payload that JSON cannot encode.

### `Command`

An immutable DTO representing an intent to change aggregate state. Named with imperative verbs (`PlaceOrder`, `RegisterUser`).

Options: Command.

Removed: `published` on commands

`published` describes an event's place in the bounded context's published language, and means nothing on a command. Protean 0.19.0 removed the option. Passing it raises `ConfigurationError`.

Guide: [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md)

### `Event`

An immutable fact representing a state change that has occurred. Named in past tense (`OrderPlaced`, `CustomerRegistered`).

Options: Event.

The schema version can be declared **either** with the `version=` class keyword **or** with a `__version__` class attribute (both default to `1`):

```
class Order(Aggregate):
    status: str | None = None


class OrderPlaced(Event, part_of=Order, version=2):
    order_id: str | None = None


class OrderShipped(Event, part_of=Order):
    __version__ = 2  # class attribute
    order_id: str | None = None
```

Guide: [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md) · Reference: [Compatibility](https://docs.proteanhq.com/dev/reference/compatibility/index.md)

#### Type strings

One type string names one class in a domain.

`domain.init()` raises `ConfigurationError` when two events or commands share a class name, at any versions. An event and a command with one name raise too. `protean check` reports the same error. The check counts these classes:

- Each event and command the domain registers.
- The fact event of each aggregate with `fact_events=True`. Two aggregates named `Order` share the name `OrderFactEvent`.
- The transition event of each process manager.
- Each copy of a class from one file that Python imports under two module paths, such as `shop.orders.events` and `orders.events`.

`register_external_event()` raises `IncorrectUsageError` when its type string is one of these:

- the type string of another class the domain mapped
- any version of the type string of an event or command the domain holds
- any version of the type string of a fact event or a process manager transition event the domain generates

When the mapping comes before the domain registers the class, `domain.init()` raises.

#### Message IDs

`metadata.headers.id` holds the ID of a message:

| Message                                                | ID                                                                     |
| ------------------------------------------------------ | ---------------------------------------------------------------------- |
| A command, from the moment `domain.process()` takes it | A UUID4                                                                |
| An event of an event-sourced aggregate                 | `<stream>-<version>`, such as `myapp::order-abc123-0`                  |
| An event of any other aggregate                        | `<stream>-<version>.<event_number>`, such as `myapp::order-abc123-0.1` |
| An event built from metadata that already holds an ID  | That ID                                                                |

Protean stores the message that a command handler or an event handler handles in `g.message_in_context`, under synchronous and asynchronous processing. A message that the handler raises or dispatches takes the `headers.id` of the handled message as its `causation_id`, and takes its `correlation_id` when the handled message has one.

#### Errors

| Exception             | When it occurs                                                                                               |
| --------------------- | ------------------------------------------------------------------------------------------------------------ |
| `ValidationError`     | A required field is missing or a field value is invalid when you create the event.                           |
| `IncorrectUsageError` | Your code assigns a value to a field after creation, or changes a list, dict or set in the event in place.   |
| `NotSupportedError`   | Your code creates an instance of an event declared with `abstract=True`. Create a concrete subclass instead. |
| `IncorrectUsageError` | A concrete event has no `part_of`.                                                                           |
| `IncorrectUsageError` | `part_of` is a class that is neither an aggregate nor a process manager, such as an entity.                  |
| `ConfigurationError`  | `part_of` is a string that names no aggregate or process manager of the domain. `domain.init()` raises it.   |
| `ConfigurationError`  | An aggregate that the event's `part_of` does not name raises the event.                                      |
| `IncorrectUsageError` | A field names an entity or an aggregate. Use a value object as the type.                                     |

### `Query`

An immutable read intent targeting a projection. The read-side counterpart of commands.

Options: Query.

Guide: [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/#defining-queries)

______________________________________________________________________

## Handlers

### `CommandHandler`

Receives commands and orchestrates aggregate state changes. Uses `@handle(CommandClass)` to route commands to handler methods.

Options: CommandHandler.

Guide: [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md)

### `EventHandler`

Reacts to domain events and orchestrates side effects. Uses `@handle(EventClass)` to route events to handler methods. `@handle("$any")` routes every event on the handler's stream that no other method of the class handles to a single catch-all method, under both synchronous and asynchronous processing. A handler class has at most one `$any` method, inherited methods included. A second one makes `domain.init()` raise `IncorrectUsageError`.

A `stream_category` or `source_stream` with no `::` gets the domain's name as a prefix. In a domain named `ecommerce`, `stream_category="all_orders"` registers as `ecommerce::all_orders`. `$all` and a value that contains `::`, such as `billing::invoice`, stay as written.

Options: EventHandler.

Guide: [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) · [Sequential processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md)

### `QueryHandler`

Processes queries and returns results from projections. Uses `@read(QueryClass)` to route queries to handler methods. Unlike `@handle`, `@read` does not wrap execution in a Unit of Work. One handler class reads a query. A second one makes `domain.init()` raise `IncorrectUsageError`.

Options: QueryHandler.

Guide: [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)

### `ApplicationService`

Orchestrates use cases by coordinating aggregates, repositories, and domain services. Uses `@use_case` for automatic Unit of Work wrapping.

Options: ApplicationService.

Guide: [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md)

______________________________________________________________________

## Read Models

### `Projection`

A denormalized, query-optimized read model used on the read side of CQRS. Projections take simple field types and value object fields. A field whose type names an entity or an aggregate raises `IncorrectUsageError`. The class statement raises it for a class. For a quoted name, the class statement or `domain.init()` raises it, whichever resolves the name. A required value object field needs a value object in the constructor. The constructor refuses the name of a single column, such as `shipping_address_city="Pune"`, with a `ValidationError` that names the value object to pass. `from_dict()` takes a dict of the value object's fields.

A projection has one identifier field. A projection that declares none gets the [added `id`](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#automatic-identity-field), also when it serves as a base class. Declare a base with the class keyword `abstract=True` to leave out the `id`, so that a subclass can declare its own identifier.

A cache-backed projection takes no database model, and a database model for one raises `IncorrectUsageError`. A cache raises it when it adds or removes a projection whose identifier is `None`.

Options: Projection.

A query with no `order_by()` call sorts by the `order_by` option, a tuple or list of field names. A leading `-` sorts a field in descending order. Name an attribute of a value object field by its path, such as `address__street`. `domain.init()` raises `IncorrectUsageError` for any other value, for a name that no query can use, and for a value object, list or dict field. On a SQL database, rows with equal sort keys come back in an undefined order, so pages read with `offset()` can repeat or skip rows. End the option with the identifier, as in `order_by=("status", "id")`, for a stable order.

Guide: [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) · [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)

### `Projector`

Maintains projections by reacting to domain events. Uses `@handle(EventClass)` to process events. Unlike event handlers, projectors explicitly target a projection and can listen to multiple stream categories. Each value in `stream_categories` gets the domain's prefix by the rule of an [event handler](#event-handler).

Options: Projector.

Guide: [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md) · [Sequential processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md)

### `ProcessManager`

A long-running coordinator that reacts to events across multiple aggregates, maintaining its own state to orchestrate multi-step workflows. It has no added `id`, and takes no `auto_add_id_field`. Two instances are equal when they have the same class and the same correlation value. An instance with no correlation value equals only itself.

A stored value object dict can stop building, such as after the value object gains a required attribute. The process manager still loads. The field holds the plain dict, and the next handled event stores that dict again. Assign a new value object to the field in a handler to replace the dict.

Protean stores the state as JSON in each transition event. On a reload, a date, a datetime or a decimal gets its field's type back. A stored value that no longer validates stays as it was stored.

Options: ProcessManager.

Guide: [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md)

______________________________________________________________________

## External Integration

### `Subscriber`

Consumes messages from external message brokers. Subscribers act as an anti-corruption layer, translating external payloads into domain operations.

While the server runs a subscriber, `g.message_in_context` holds the message. With `message_processing = "sync"`, Protean does not set it.

| Attribute                 | Value                                                                                    |
| ------------------------- | ---------------------------------------------------------------------------------------- |
| `metadata.headers.id`     | The payload's `metadata.headers.id`, or the id from the broker when the payload has none |
| `metadata.headers.stream` | The broker stream the message came from                                                  |
| `data`                    | The payload `dict`                                                                       |

A subscriber with `idempotent=True` has these rules:

- **Message id**: The payload carries a text id of up to 255 characters at `metadata.headers.id`. Without one, Protean raises `InsufficientDataError` and does not call the subscriber.
- **Database**: `domain.init()` raises `ConfigurationError` when `database` names a provider that is not configured, or one with `managed = false`.
- **Event-sourced aggregates**: The subscriber cannot save an event-sourced aggregate, directly or through a synchronous command, when the event store commits on its own connection. The commit raises `IncorrectUsageError` and stores none of the aggregate's events. The event store keeps the command.

[Exactly-once effect](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect) states what the option covers on each database.

Options: Subscriber.

Guide: [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)

______________________________________________________________________

## Persistence

### `Repository`

Persistence abstraction for aggregates. Protean provides a default repository automatically. A custom repository adds domain-specific queries.

Options: Repository.

Guide: [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md)

### `EventSourcedRepository`

Persistence abstraction for an event-sourced aggregate. It loads the aggregate from its event stream. `add()` hands the aggregate's events to the Unit of Work, which appends them to the event store on commit. `part_of` names an event-sourced aggregate.

Guide: [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md)

### `DatabaseModel`

Maps a domain element to a specific database schema. Used to customize how aggregates, entities or projections are stored.

Options: DatabaseModel.

#### Renamed columns

A model with `database_type` set renames the stored column or document field of an attribute. The form depends on the adapter:

| Adapter                                            | Form                                                                       |
| -------------------------------------------------- | -------------------------------------------------------------------------- |
| SQLAlchemy (PostgreSQL, SQLite, SQL Server, MySQL) | `name = sa.Column("full_name")` or `name = orm.mapped_column("full_name")` |
| Memory, Elasticsearch                              | `name = "full_name"`                                                       |

A query, a sort and an index keep the domain name. A query raises `KeyError` for a stored name, an unknown name, a whole value object, a parent object or a child entity field. A `raw()` query names the stored columns. `stored_names()` returns the stored name of each attribute.

`Domain.init()` raises `IncorrectUsageError` for an element with two attributes under one query name, such as a field `ship__city` beside a value object field `ship` with the attribute `city`. A stored name that starts with `-` also raises `IncorrectUsageError`, because a leading `-` in a sort key means descending order.

A renamed SQLAlchemy column takes its type, `nullable` and `unique` from the field when the declaration leaves them out. A trait that the column states wins.

A rename with `database_type` unset raises `IncorrectUsageError`. So does a model that stores two inner fields of one value object under one name, when the domain registers the model or at `Domain.init()`.

#### Unknown names

A name that is neither a field of the element nor a stored attribute raises `IncorrectUsageError`. The model raises at registration, except in three cases that wait for the next `domain.init()` or `domain.check()`:

- `part_of` names its class by a string.
- The name starts with the name of a field and an underscore, as in `address_city`, and that field's annotation names a class that Protean has not resolved yet, as in `address: "Address | None"`.
- The model belongs to an entity, and Protean has not yet added the links of that entity.

Guide: [Database Models](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md)

______________________________________________________________________

## Schema Evolution

### `Upcaster`

Transforms a stored event from one schema version to the next, so handlers receive the current version. `event_type` names the event, and `from_version` and `to_version` name the two versions.

Each version is an integer of at least 1. Any other value, `True` and `False` included, raises `IncorrectUsageError`. `domain.init()` raises `ConfigurationError` when `event_type` is a class the domain does not register and a registered event or command has the same class name.

Options: Upcaster.

#### Errors

| Exception              | When it occurs                                                                                                   |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError`  | An upcaster has no `event_type`, `from_version` or `to_version`.                                                 |
| `IncorrectUsageError`  | `event_type` is a class that is no event.                                                                        |
| `IncorrectUsageError`  | A version is no positive integer, or both versions are the same.                                                 |
| `ConfigurationError`   | `event_type` is a name or a class, and no registered event or command has that name.                             |
| `ConfigurationError`   | `event_type` is a class that the domain has not registered, and a registered event or command has the same name. |
| `ConfigurationError`   | Two upcasters have the same `event_type` and `from_version`.                                                     |
| `ConfigurationError`   | The versions form a cycle, such as `1→2` and `2→1`.                                                              |
| `ConfigurationError`   | The upcasters of one event end at two versions, such as `1→2` and `3→4`.                                         |
| `ConfigurationError`   | The upcasters end at a version other than the event's `__version__`.                                             |
| `DeserializationError` | Protean reads a payload at a version that no upcaster converts.                                                  |
| `DeserializationError` | An upcaster reads a field that the payload lacks.                                                                |

`domain.init()` raises each `ConfigurationError`.

Guide: [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md)
