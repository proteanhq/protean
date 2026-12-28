# Fitness Function Catalog

Every diagnostic `protean check` can report, grouped by category. Each entry lists the rule's category and severity level, why it fires, and how to fix it.

For a task-oriented walkthrough (running the checks, suppressing findings, and wiring them into CI) see the [Architecture Fitness Functions guide](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/index.md). For the JSON/SARIF shape of a finding and the CLI flags, see the [`protean check` reference](https://docs.proteanhq.com/dev/reference/cli/check/index.md).

Each diagnostic carries a stable **code** (e.g. `AGGREGATE_TOO_LARGE`). A code is a public identifier you can rely on in CI gates, suppression lists, and SARIF consumers: renaming or removing one is a breaking change. Every code and its metadata live in one place, `protean.ir.diagnostics`, so what you match on here is what the tool emits.

## Severity levels

| Level     | Meaning                                                                                          |
| --------- | ------------------------------------------------------------------------------------------------ |
| `error`   | Code that fails at runtime. Fails `protean check` with exit `1` at every `[lint].level`.         |
| `warning` | A likely design problem worth addressing. Gates CI at the default `[lint].level = "warn"` floor. |
| `info`    | An advisory observation. Never gates CI unless `[lint].level = "info"`.                          |

An `error` diagnostic counts in the report's `counts.errors`, so the report's `status` is `fail`. `suppress_checks` and `[lint.suppressions]` silence it like any other code.

Validator **errors** (malformed domains that cannot build an IR) are a second fatal class. They are not listed here, and they always exit `1`.

The coded exceptions raised at init and by runtime accessors (the `kind = "raise"` codes) are catalogued separately in [Init-time and Runtime Diagnostics](https://docs.proteanhq.com/dev/reference/init-diagnostics/index.md).

______________________________________________________________________

## Aggregate Design

Rules on the design of aggregates and of the other elements in a domain.

### CROSS_AGGREGATE_REFERENCE

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** Aggregates coordinate other aggregates by identity, not by object reference (Vernon's Rule 3). A `Reference` to another aggregate's root couples the two into one object graph and invites a single transaction to span both clusters.

**Fix.** Hold the other aggregate by its identifier instead of a `Reference`. Replace the `Reference` with a field of the other aggregate's shared identity type (for example `<other>_id: <Other>Id`) and load the other aggregate through its own repository when needed.

### ES_AGGREGATE_NO_EVENTS

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** An event-sourced aggregate reconstitutes its state by replaying its events. With no events registered it can record no state changes and cannot be rebuilt from its stream.

**Fix.** Declare at least one domain event with `part_of=<Aggregate>` and raise it from the aggregate's behaviour, or drop `event_sourced=True` if the aggregate is not meant to be event-sourced.

### ES_STATE_CHANGED_OUTSIDE_APPLY

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `error`            |

**Why.** An event-sourced repository stores only the aggregate's events. It rebuilds the aggregate by replaying them through its `@apply` methods. A field change outside an `@apply` method never reaches the event store, so Protean raises `IncorrectUsageError` if the method runs outside an `@apply` method. `protean check` reports the method before it runs.

The rule reads the methods of each event-sourced aggregate and of each entity inside one. It reports a method that changes a field of its own class through `self` in one of these ways:

- It assigns the field: `self.balance = amount`.
- It augments the field: `self.balance += amount`.
- It deletes the field: `del self.nickname`.
- It calls the `add_<field>` or `remove_<field>` helper of a `HasMany` field: `self.add_entries(entry)`.
- It calls a method that changes a `List` or `Dict` field in place: `self.tags.append(tag)` or `self.meta.update(values)`. The methods are `append`, `extend`, `insert`, `pop`, `remove`, `clear`, `sort`, `reverse`, `update`, `setdefault` and `popitem`.
- It assigns or deletes an item of a `List` or `Dict` field: `self.tags[0] = tag` or `del self.meta[key]`. An item nested inside the field's value counts too: `self.meta["history"].append(value)`.

A field is a declared field or an attribute that a field stores, such as the `<name>_id` of a `Reference`. The rule reports each field once per method, at its first change.

The rule skips abstract aggregates, `@apply` methods, dunder methods such as `__init__`, `model_post_init`, class methods and static methods. An `@apply` method is one the aggregate registers as an event handler, so `apply` imported under another name counts, and another decorator named `apply` does not. The rule also skips each method that an `@apply` method calls, directly or through other methods. Such a method can be a private helper or an entity method that the `@apply` method calls on a child. A call on `self` reaches the method of that name in the caller's own class. A call on a parameter of the `@apply` method, such as the event, reaches no method. So does a call on a field of `self` that is not an association, such as `self.meta.update(values)`. A call on any other object, such as a child taken from an association or a loop variable, reaches every entity method of that name in the aggregate's cluster. The match goes by name only. A call such as `payload.update(values)` on a local name in an `@apply` method reaches every entity method named `update`, and the rule skips each of them. A method that an `@apply` method calls is skipped even when a business method also calls it.

The rule reads the methods of aggregates and entities. It reads only `self` writes in the method's own body. It does not report these writes:

- A write through another name, such as `line.quantity = 2` on a child in an aggregate method, or through an alias bound with `:=`.
- A write to an attribute of a value that `self` holds, such as `self.rows[0].label = "x"`.
- A write in a nested function or a lambda.
- A write through `setattr`.
- A write in an inherited method.
- A write in a property setter. The rule reads only the first method of each name, which for a property is its getter.
- An assignment, an augmented assignment, a delete or a helper call in a method whose expressions nest deeper than Python's recursion limit. The rule reads no facts for such a method and reports only its in-place changes.
- A write in a command handler, an event handler or an application service.
- An in-place change to a list or dict that a call returns, such as `self.meta.get("history").append(value)`.
- A method call that changes a set field, such as `self.labels.add("x")`. The rule does report an augmented assignment, such as `self.labels |= {"x"}`.
- A call of a method that lists and dicts lack, on a set inside an untyped `List()` field, such as `self.rows[0].add("x")`.
- A field assignment in a `model_post_init` override, after the call to `super().model_post_init(context)`.
- A call of `append`, `extend`, `remove`, `pop` or `clear` on a `HasMany` field, or a `del` of its items, such as `self.entries.append(entry)`.

The rule does not report `insert`, `sort`, `reverse` or an index assignment on a `HasMany` field. Each of them raises `NotSupportedError` at run time, inside an `@apply` method too.

Outside an `@apply` method of an event-sourced aggregate, Protean still raises `IncorrectUsageError` at run time for each write in the list above. The rule also leaves out an in-place change to a container that Protean does not track, such as `self.amounts.append(amount)` on a `ValueObjectList` field.

**Fix.** Raise an event that carries the new value, and change the field in that event's `@apply` method:

```
# fragment
class Account(Aggregate, event_sourced=True):
    balance = Float(default=0.0)

    def deposit(self, amount: float) -> None:
        self.raise_(Deposited(account_id=self.id, amount=amount))

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount
```

### POST_INIT_NEVER_CALLED

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** Protean builds aggregates, entities, value objects, commands, events, queries, projections and process managers on Pydantic models. Pydantic never calls `__post_init__` on a model, so the method and every check in it never run. The rule also reports a `__post_init__` that the element inherits from a base class or a mixin.

**Fix.** On an aggregate, entity or value object, move a validation rule into an `@invariant.post` method. On a command, event, query, projection or process manager, state the rule as a field option such as `required` or `max_length`. Move other setup into a field default or into the code that creates the element.

The check in this `__post_init__` never runs:

```
# fragment
class EmailAddress(ValueObject):
    address = String(max_length=254)

    def __post_init__(self):
        if "@" not in self.address:
            raise ValueError("Invalid email address")
```

Protean runs the invariant each time it builds the value object:

```
from protean import Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain(name="Mailing")


class EmailAddress(ValueObject):
    address = String(max_length=254, required=True)

    @invariant.post
    def address_has_an_at_sign(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email address"]})
```

The rule reads the class and never the method bodies. A `model_post_init` override that calls `super().model_post_init(context)` and then `self.__post_init__()` makes the method run, and the rule still reports the element. Add `POST_INIT_NEVER_CALLED` to the element's `suppress_checks` option in that case. The option does not pass from an abstract base to its subclasses, so set it on each concrete element.

### ENUM_COMPARED_WITH_RAW_VALUE

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** A field annotated with an Enum class holds an Enum member. A plain Enum member never equals its value, so `self.status == "shipped"` is always false. A `StrEnum` or `IntEnum` member equals its value, and the check reports it too, so every Enum field is compared in one form.

**Fix.** Compare the field with the Enum member, such as `self.status == OrderStatus.SHIPPED`. When no member holds the value, add the member or correct the value.

The check reads `==`, `!=`, `in` and `not in` tests of `self.<field>` in an element's own methods. The other operand is a text or `int` literal, a `<Enum>.<MEMBER>.value` expression, or a list, tuple or set literal of those.

See the [ENUM_COMPARED_WITH_RAW_VALUE reference](https://docs.proteanhq.com/dev/concepts/protean-check/rules/enum-compared-with-raw-value/index.md) for the exact scope and the cases the check skips.

### PLAIN_ALIAS_FIELD_TYPE

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** Python replaces a plain alias such as `CustomerId = str` with its value. The field is then a `str`, and the IR cannot record that it holds a customer's identity. A `type` statement keeps the name.

**Fix.** Declare the alias with a `type` statement:

```
# Reported
CustomerId = str

# Fixed
type CustomerId = str
```

The message and the suggestion hold the lines to write. Two kinds of field need a new declaration too.

A `type` statement is legal in fewer positions than a plain alias. [Shared field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) lists them. For a field declared by annotation alone or with `field()`, any other position needs one `type` statement for the field's whole type:

```
# Reported
CustomerId = str

class Order(Aggregate):
    customer_ids: list[CustomerId | None]

# Fixed
type CustomerIds = list[str | None]

class Order(Aggregate):
    customer_ids: CustomerIds
```

A field of a mixin, which is a plain class that elements inherit from, takes a `type` statement only with `field()` or a field function:

```
# Reported
CustomerId = str

class HasCustomer:
    customer_id: CustomerId

# Fixed
type CustomerId = str

class HasCustomer:
    customer_id: CustomerId = field()
```

The check does not read the key of a `dict`. For a field declared by annotation alone or with `field()`, Protean refuses a key that is a `type` statement. When the alias is also a key of such a field, as in `scores: dict[CustomerId, int]`, write the key as `str`.

A field declared with a field function, such as `customer_id: CustomerId = String()`, gets the finding too. After the fix, the IR still records no name for that field. To record the name, declare the field with `field()` or with the annotation alone.

The check reads the fields of every element that has fields, inherited fields included. It reports an alias only when both of these hold:

- A module in the domain's folder assigns the alias, at any depth. A subfolder with its own `domain.toml`, `.domain.toml` or `pyproject.toml` belongs to another domain, and the check reports no alias from it. The check also leaves out a hidden folder, `__pycache__`, and a folder that holds `pyvenv.cfg`, `alembic.ini` or `script.py.mako`. For a module imported through a symlink, the location of the real file decides.
- Apart from `dict` keys, the alias is built only from simple types, such as `str`, `int` or `Decimal`, and from `list`, `set` and `dict`. A collection can hold `Any` or another collection, and a union counts too. Examples are `list[dict[str, Any]]` and `dict[str, Any] | list[Any]`. The check ignores the type of a `dict` key, so it also reports an alias of `dict[Status, int]`, where `Status` is an Enum. Protean accepts that alias only on a field declared with a field function, such as `Dict()`.

The check reads the names written in the field's annotation. It does not read the value of a `type` statement that the annotation names. Annotations that it reports include `CustomerId | None`, `list[CustomerId]`, `dict[str, CustomerId]` and the union `Payload | Items`. It follows an import that is a top-level statement of its module. When `__init__.py` re-exports an alias with such an import, the finding names the module that assigns the alias. A field that uses several plain aliases gets one finding that names each alias.

The check reports nothing for an alias of an Enum, a value object, an entity or a custom class. The other main forms it skips are:

- an alias of `Any`, `Literal`, `Annotated` or `NewType`,
- an alias that reaches the module through `from ... import *`,
- an alias assigned or imported inside another statement, such as `if` or `try`,
- an alias whose name is also bound in the body of the class that declares the field, or in a function around that class, such as an alias imported inside that function,
- an alias that the annotation subscripts, such as `Items[str]` for `Items = list`,
- an alias inside a call in the annotation, such as `customer_ids: List(content_type=CustomerId)`,
- an alias assigned by unpacking, such as `CustomerId, LineId = str, int`,
- an alias annotated with anything except `TypeAlias`, such as `CustomerId: type[str] = str`,
- an alias whose value is a quoted string, such as `CustomerId = "str"`,
- a field annotated inside another statement of the class body, such as `if`,
- a field annotated in a class that shares its name with another class in the same scope of the module,
- an alias or an element whose source file cannot be read or parsed.

### VALUE_OBJECT_ENTITY_MISMATCH

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `warning`          |

**Why.** `OrderItem.from_value_object(item)` passes the value object's values to the entity and compares no fields. When no value reaches an entity field, the entity takes the default or raises `ValidationError`. When the value object accepts a value that the entity refuses, the error shows up only when a handler runs.

**Fix.** Declare the field on the value object with the entity's type and limits, such as `sku: str = field(max_length=20)` on both. Suppress the finding for a `Reference`, `HasMany` or `HasOne` field, because no declaration on the value object clears it.

The check reports one finding for each field that is missing or differs. It skips the `id` that Protean adds, an `auto()` field and a `timestamp()` field, among others.

See the [VALUE_OBJECT_ENTITY_MISMATCH reference](https://docs.proteanhq.com/dev/concepts/protean-check/rules/value-object-entity-mismatch/index.md) for the options it compares and the calls it reads.

### AGGREGATE_TOO_LARGE

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `info`             |

**Why.** A large aggregate is a consistency boundary and contention hotspot; oversized clusters are hard to keep transactionally consistent.

**Fix.** Split the aggregate into smaller aggregates, or raise `[lint] aggregate_size_limit` (default `5` entities) if the size is intentional.

### HANDLER_TOO_BROAD

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `info`             |

**Why.** A handler for many message types collects unrelated responsibilities and becomes hard to reason about.

**Fix.** Split the handler into focused handlers, or raise `[lint] handler_breadth_limit` (default `5` message types) if the breadth is intentional.

### EVENT_WITHOUT_DATA

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `info`             |

**Why.** An event with no fields carries no information beyond its name, so consumers cannot react to what actually changed.

**Fix.** Add fields capturing the state change, or confirm the event is intentionally a bare signal.

### AGGREGATE_NO_INVARIANTS

|              |                    |
| ------------ | ------------------ |
| **Category** | `aggregate_design` |
| **Level**    | `info`             |

**Why.** An aggregate is a consistency boundary. With no pre- or post-invariants it enforces no business rules and is usually an anemic data holder rather than a true aggregate.

**Fix.** Add one or more `@invariant.pre` or `@invariant.post` methods expressing the business rules the aggregate must always satisfy, or reconsider whether this concept is an aggregate at all.

______________________________________________________________________

## Bounded Context

Rules that preserve independent decomposition and the ports-and-adapters boundary.

### CIRCULAR_CLUSTER_DEPENDENCY

|              |                   |
| ------------ | ----------------- |
| **Category** | `bounded_context` |
| **Level**    | `warning`         |

**Why.** When aggregate clusters hold circular identity references to each other, you cannot decompose, deploy, or event-source the aggregates independently.

**What links two clusters.** The rule reads the fields of each cluster's aggregate and entities:

- **Shared identity type:** A field declared by annotation, such as `customer_id: CustomerId`, links its cluster to each other aggregate whose identifier is declared with the same type and `auto()` or `field()`, such as `customer_id: CustomerId = auto(identifier=True)`. An annotation such as `CustomerId | None`, `list[CustomerId]`, `set[CustomerId]` or `dict[str, CustomerId]` adds the same link.
- **Shared identity type with a field function:** With `type CustomerId = str`, a declaration such as `customer_id: CustomerId = Identifier()` or `Auto(identifier=True)` does not record the shared type. As a field it adds no link, and as an identifier it receives none. When `CustomerId`, or a shared type it is built from, holds a `field()`, the same declaration raises `IncorrectUsageError`.
- **Shared type built from another:** The field also adds the links of the inner type.
- **Value object:** A field of a value object that the cluster embeds adds the same link. The rule also reads the value objects nested inside it.
- **`Reference`:** The field links its cluster to the aggregate it targets.
- **Identifier:** An identifier field adds no link, so two aggregates can use one shared type as their key.
- **Bare `str` or `int`:** The field names no target and adds no link. Declare the field with a [shared identity type](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#refer-to-another-aggregate-by-its-identity) so the rule can read the link.

**Fix.** Break the cycle by replacing one direction of the reference with a domain event or a process manager that coordinates the two aggregates asynchronously.

### INFRA_IMPORT_IN_DOMAIN

|              |                    |
| ------------ | ------------------ |
| **Category** | `bounded_context`  |
| **Level**    | `warning` (opt-in) |

Off by default. Enable with `[lint].check_infra_imports = true`; the rule then AST-parses each resolvable domain element's source module.

**Why.** Domain elements must not depend on concrete infrastructure adapters; importing from `protean.adapters` couples the domain layer to a specific adapter and breaks the ports-and-adapters boundary.

**Fix.** Remove the `protean.adapters` import from the domain module. Depend on domain-layer abstractions and let the adapter be wired through the domain's provider configuration instead.

### ADAPTER_CALL_IN_DOMAIN

|              |                    |
| ------------ | ------------------ |
| **Category** | `bounded_context`  |
| **Level**    | `warning` (opt-in) |

Off by default. Enable with `[lint].check_adapter_calls = true`. It is gated separately from `check_infra_imports`, so you can switch the two rules on independently. This rule reads method bodies instead of the module's import list. It catches a call whose import was aliased or made locally.

**Why.** Domain elements must not depend on concrete infrastructure adapters. Calling into `protean.adapters` from a domain method couples the domain layer to a specific adapter at runtime and breaks the ports-and-adapters boundary.

**Fix.** Remove the `protean.adapters` call from the domain method. Depend on domain-layer abstractions and let the adapter be wired through the domain's provider configuration instead.

See the [ADAPTER_CALL_IN_DOMAIN reference](https://docs.proteanhq.com/dev/concepts/protean-check/rules/adapter-call-from-domain/index.md) for the exact scope and the receivers it resolves.

______________________________________________________________________

## Handler Completeness

Rules that flag missing or misplaced write, read, and reaction paths.

### UNHANDLED_EVENT

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** An event with no registered handler is published but never consumed, so a state change goes unobserved.

**Fix.** Register an event handler, projector, or process manager for this event, or mark it `published=True` if it is intentionally external.

### UNRAISED_EVENT

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `info`                 |

**Why.** The event is declared and wired, but no aggregate or entity method raises it. The check reads only aggregate and entity method bodies, so an event raised from a command handler, subscriber, or module-level factory is outside its scope and still shows here.

**Fix.** Raise the event from the aggregate or entity method that makes the change it records, or remove the event if nothing produces it.

`UNRAISED_EVENT` is an advisory. The check correlates a raise to a construction inside one method, so it still reports an event raised through a helper (`self._emit(Placed(...))` calling `self.raise_(e)`) or from caller code such as a command handler or subscriber. Suppress the code where a documented pattern raises the event outside an aggregate or entity method.

### UNUSED_COMMAND

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** A command with no handler cannot be processed, so the intent it represents can never be fulfilled.

**Fix.** Add a command handler method for this command, or remove the command if it is unused.

### ES_EVENT_MISSING_APPLY

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** An event-sourced aggregate rebuilds its state by applying events; an event without an `@apply` handler cannot be applied. Raising or replaying it raises `IncorrectUsageError` at runtime.

**Fix.** Add an `@apply` method on the aggregate for this event.

### PUBLISHED_NO_EXTERNAL_BROKER

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** Events marked `published` are meant to leave the bounded context, but with no external broker configured they are only dispatched internally.

**Fix.** Configure `outbox.external_brokers`, or remove `published=True` if the events are internal.

### AGGREGATE_WITHOUT_COMMAND_HANDLER

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** An aggregate with no command handler has no write path, so nothing can change its state.

**Fix.** Add a command handler for the aggregate, or model it as a read-only projection if no writes are expected.

### PROJECTION_WITHOUT_PROJECTOR

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** A projection with no projector is never populated, so queries against it will always return empty.

**Fix.** Add a projector for the projection, or set `externally_populated=True` if it is filled by a subscriber.

### UNSOURCED_PROJECTION_FIELD

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `info`                 |

**Why.** A projection field that no projector method writes is a dead column, unless a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) method fills it. A dead column renders in the read model and carries a type, but nothing ever fills it. The check reads what a projection's projector methods write, either constructing the projection with the field as a keyword or writing it as an attribute. The check stays conservative in four ways. A construction whose field set it cannot read (a `**kwargs` splat, or a positional argument as in `Projection(data, key=...)`, which raises `TypeError` at runtime) disables the check for the whole projection. The check skips a projection with no observed write at all. The `identity_field` is exempt, because the framework fills it on write. A `@computed` field is exempt. These attribute writes are not counted as filling a field: a `del record.field`, which unbinds rather than fills; a write on one of an `@on` handler's own parameters (`self.field = ...`, `event.field = ...`), which is not a write to the record; a write on the receiver of any other projector method (`self.field = ...` in a helper), which is the projector rather than the record; and a write whose name is not a field of this projection. The level is `info` because the check works from observed writes. A projector may write some fields and fill a sibling field only through a helper, a dict splat, or a bulk `update(...)`. The check cannot follow those paths, so it can still flag that sibling field.

**Fix.** Write the field from the projector method that handles the event carrying it, or drop the field from the projection if nothing sources it.

### QUERY_HANDLER_WITHOUT_QUERY

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** A projection with a query handler but no query has a read path that nothing can invoke, because no query is registered for the handler to serve.

**Fix.** Register a `Query(part_of=<projection>)` for the handler to serve, or remove the query handler if the projection needs no read path.

### PROJECTOR_HANDLES_ORPHANED_EVENT

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** A projector handling an event the domain does not register is wired to a type that can never be dispatched. It is usually a stale reference after a rename or removal.

**Fix.** Register the event, or remove the handler for the orphaned type from the projector.

### COMMAND_HANDLER_CROSS_CLUSTER

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** A command handler that processes another cluster's command puts that aggregate's write path outside its consistency boundary.

**Fix.** Move the command handler into the owning cluster, or model the interaction as an event reaction across the boundary.

### EVENT_HANDLER_FOREIGN_EVENT

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `warning`              |

**Why.** An event handler should react to events of its own aggregate cluster. Handling another cluster's event couples two aggregates through the handler and is often better expressed as a Process Manager coordinating the two.

**Fix.** Move the handler into the owning cluster, or introduce a `ProcessManager` that reacts to the source event and issues a command into this cluster.

### SUBSCRIBER_NO_STREAMS

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `info`                 |

**Why.** A subscriber with no stream has nothing to consume, so it is registered but can never be invoked.

**Fix.** Set the subscriber's `stream`, or remove the subscriber if it is unused.

### PROCESS_MANAGER_UNCLOSED

|              |                        |
| ------------ | ---------------------- |
| **Category** | `handler_completeness` |
| **Level**    | `info`                 |

**Why.** A process manager with no `end=True` handler never signals completion, so its instances accumulate without being retired.

**Fix.** Mark the terminating handler with `end=True` so the process manager closes its instances.

______________________________________________________________________

## Naming Conventions

Advisory rules that keep element names aligned with their role in the ubiquitous language. All are `info`-level.

### EVENT_NOT_PAST_TENSE

|              |                      |
| ------------ | -------------------- |
| **Category** | `naming_conventions` |
| **Level**    | `info`               |

**Why.** A domain event records a fact that has already happened, so a past-tense name (`OrderPlaced`) reads truthfully; a gerund (`OrderPlacing`) describes an in-flight action and reads like a command.

**Fix.** Rename the event to the past tense (e.g. `OrderPlaced`).

### COMMAND_NOT_IMPERATIVE

|              |                      |
| ------------ | -------------------- |
| **Category** | `naming_conventions` |
| **Level**    | `info`               |

**Why.** A command expresses an intent to act, so a verb-first imperative name (`PlaceOrder`) reads truthfully; a noun-like name (`OrderCreation`) obscures the intent.

**Fix.** Rename the command to a verb-first imperative phrase (e.g. `PlaceOrder`). If the name already starts with a verb Protean does not know (`AdjustStock`), add the verb to [`[lint].command_verbs`](https://docs.proteanhq.com/dev/reference/configuration/#lint) in `domain.toml`.

### AGGREGATE_NOT_NOUN

|              |                      |
| ------------ | -------------------- |
| **Category** | `naming_conventions` |
| **Level**    | `info`               |

**Why.** An aggregate models a thing in the domain, so a noun name (`Order`) reads truthfully; a gerund, verb, or adjective (`OrderProcessing`) reads like a process or capability rather than an entity.

**Fix.** Rename the aggregate to the domain-concept noun it represents (e.g. `Order` rather than `OrderProcessing`).

______________________________________________________________________

## Persistence

### ES_APPEND_MIXED_WITH_DATABASE_WRITE

|              |               |
| ------------ | ------------- |
| **Category** | `persistence` |
| **Level**    | `error`       |

**Why.** The memory event store, Message DB and a SQL event store with its own `database_uri` commit an append on a connection of their own. A Unit of Work that appends an event-sourced aggregate's events and also writes to a database cannot commit both together. The Unit of Work refuses the mix at commit and raises `IncorrectUsageError`. The check reports the handler before it runs.

The rule reports two shapes:

1. A command handler, event handler, projector or process manager method that calls `add` on the repository of an event-sourced aggregate and on the repository of a state-based aggregate or a projection.
1. A subscriber registered with `idempotent=True` that calls `current_domain.process(...)` synchronously with a command of an event-sourced aggregate that a command handler handles. The subscriber's idempotency marker is the database write. A call is synchronous when it passes `asynchronous=False`, or passes no `asynchronous` argument or `asynchronous=None` while `command_processing` is `"sync"`.

For the handler shape, the rule's control-flow analysis reports a method only when it can place both writes in one normal run. A normal run ends at the method's end or at a `return`. The rule drops a run that ends in an exception the method does not catch.

The rule does not evaluate conditions, except that a `while True:` loop ends only at a `break`. It does not resolve exception types either. It assumes that an exception can miss every named handler, `except BaseException:` included. It also assumes that `contextlib.suppress(...)` with an exception type can stop an exception or let it through, and that every other context manager lets it through. A bare `except:` catches every exception of its `try` body. An exception raised in a handler, in the `else` or `finally` block, or while a handler's type is evaluated still leaves the `try`. The rule assumes that a call or a name lookup in any of those places can raise.

The rule reads a write in a decorator, a default value or a base class of a nested definition. It leaves out a write in an annotation, or in the body of a nested function, lambda or class.

The rule also treats a generator expression as consumed where the expression appears, even when the method never iterates it. If nesting exceeds the analysis bound, the rule uses every pair of writes in the method. These approximations can report a method even when no concrete run makes both writes. The two tests in the following example exclude each other at run time:

```
# fragment
if event.name:
    current_domain.repository_for(Account).add(account)
if not event.name:
    current_domain.repository_for(Customer).add(customer)
```

For this example, split the method to keep the writes on separate runs, or add `ES_APPEND_MIXED_WITH_DATABASE_WRITE` to the handler's `suppress_checks`. The suppression silences the rule for every method of the handler class.

A SQL event store with no `database_uri` shares the default database's transaction, so the rule reports nothing for it.

The rule reports an `add` of an event-sourced aggregate whether or not the aggregate raised events. The Unit of Work refuses the commit only when that aggregate has events to append.

In the subscriber shape, the rule reads the aggregate that the command belongs to. It does not read what the command handler writes. A command handler that writes only state-based aggregates for a command of an event-sourced aggregate is still reported. A command of a state-based aggregate whose handler adds an event-sourced aggregate is not reported.

**Fix.** In a handler, keep one aggregate per Unit of Work. Have the event-sourced aggregate raise an event, and change the state-based aggregate or the projection in a handler of that event. In a subscriber, drop `idempotent=True` and pass the subscriber's name and the broker message's id as the command's `idempotency_key`.

The rule reads one method body at a time. It resolves a repository from `current_domain.repository_for(X)`, called inline or bound to a local name with one assignment that reaches the call. It resolves a command the same way from its construction. It reports only the two shapes above, and only a call written in that form. It reports no other spelling, such as a write in a helper method, a repository held on `self`, a name with two reaching assignments, or an `asynchronous` argument that is not a literal `True`, `False` or `None`. It also reports no other idempotent handler, such as an idempotent subscriber that calls `add` on an event-sourced aggregate's repository or an idempotent projector that processes a command synchronously. The Unit of Work still refuses each of these mixes at commit.

### HANDLER_PERSISTS_AND_CALLS_OUT

|              |               |
| ------------ | ------------- |
| **Category** | `persistence` |
| **Level**    | `info`        |

**Why.** A handler method runs inside a Unit of Work, and the transaction opens at its first repository access. An external call after that point holds row locks and a pooled connection for as long as the call takes. A retry re-runs the whole method and re-issues the call.

**Fix.** Split the method: one that persists, and one that calls out. A method that touches no repository runs no transaction, so the call costs only wall-clock time. When the call must follow the write, have the persisting method raise an event. A handler for that event then makes the call.

`HANDLER_PERSISTS_AND_CALLS_OUT` is an advisory instead of a warning, because a handler that needs the call's result to compute its write is expected to do both in one method. Pass the remote system's idempotency key so a retry does not duplicate the effect, and silence the check on that handler with `suppress_checks`.

Process managers are covered too: their dispatch loop wraps each method in its own Unit of Work, so the hazard is the same. The remedy differs, though. Every process-manager method drives a state transition. The transition is persisted after each method. So splitting a method in two records two transitions where you wanted one. Have the process manager raise an event and let a plain handler make the call instead.

The rule is import-driven. It resolves two kinds of call in a method: a `repository_for(...)` call, which counts as the persist, and a call into a known I/O library. The rule does not resolve the `repo.get(...)` and `repo.add(...)` calls that follow a `repository_for`, and never guesses at them.

A run is one path through the method body. The rule reports an I/O call only when one run reaches the call after a persist. Outside a loop, a persist in an `if` branch and a call in its `else` branch sit on separate runs, so the rule does not report them.

When the branch that persists returns or raises, its run leaves the method and skips the code after the branch. The rule does not report a call in that code. In these cases the run goes on, and the rule reports a call that it reaches:

- A `finally` block around the branch runs after a `return` or an exception.
- An `except` block around the branch can catch the exception. The run then continues in that block and after the `try` statement.
- A `with contextlib.suppress(...)` block around the branch can stop the exception. The run then continues after the `with` block.

The iterations of a loop belong to one run. The rule reports a loop whose body calls out and then persists when another iteration can start after the persist. The second iteration then calls out while the first iteration's write is still in the open transaction. When no other iteration can start after the persist, the rule does not report the loop. A `break` ends only the innermost loop, so an outer loop can still start another iteration.

Inside one statement, the order in which Python runs two calls can differ from their order in the source. The rule follows the run order, except for a generator expression. It treats a generator expression as consumed where the expression appears, even when the method iterates it later or never. The arguments of a call run before the call, so the rule reports `httpx.post(url, json=...)` when an argument calls `repository_for(...)`. A comprehension runs its first iterable before its element. The rule reports a comprehension that calls `httpx.post(...)` for each result of a `repository_for(...)` query. It does not report a comprehension that persists each item of one `httpx.get(...)` response.

The rule never evaluates conditions. It assumes that an `if` test can pass or fail, so it reports a method that persists under `if event.name:` and calls out under a later `if not event.name:`. Add `HANDLER_PERSISTS_AND_CALLS_OUT` to the handler's `suppress_checks` for such a method. A `while True:` loop ends only at a `break`, a `return` or an exception.

[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](#es-append-mixed-with-database-write) follows the same run rules for exceptions, context managers and nested definitions. The two rules differ in these ways:

- **Order:** `HANDLER_PERSISTS_AND_CALLS_OUT` counts an I/O call only after a persist. `ES_APPEND_MIXED_WITH_DATABASE_WRITE` counts two writes in either order.
- **Exceptions:** `HANDLER_PERSISTS_AND_CALLS_OUT` also counts a run that ends in an exception, because the call already held the transaction open.
- **Endless loops:** `HANDLER_PERSISTS_AND_CALLS_OUT` also counts a run that never leaves a loop, including a loop in a `finally` block.
- **Deep nesting:** `HANDLER_PERSISTS_AND_CALLS_OUT` reports nothing for a method whose nesting exceeds the analysis bound.

The analysis bound is at most 200 levels of statements and expressions, one inside another. The branches of an `elif` chain share one level. So do the links of a call chain and the operands of a long `+`.

The rule reads one method body at a time and reports only calls it can resolve statically. An event named `publish` shares its name with an I/O call. The rule does not count its construction when the name resolves to the module that defines the event. It counts the construction when the name is imported through a package that re-exports the event. The rule does not flag a persist delegated to a helper the method calls, a repository held on `self`, a persist through the event store instead of `repository_for`, an I/O client reached through a local variable or a subscript, or a port or adapter held on `self`. A port held on `self` is missed whatever its method is called. A port imported at module level or inside the method counts only when its method is named `publish`, `send_email`, `sendmail`, `send_message` or `urlopen`, so `gateway.charge()` is not seen. A clean report is not proof; when in doubt, keep the external call out of any method that also persists. See [ADR-0031](https://github.com/proteanhq/protean/blob/main/docs/adr/0031-handlers-persist-or-call-out.md).

### UNBOUNDED_INDEXED_STRING

|              |               |
| ------------ | ------------- |
| **Category** | `persistence` |
| **Level**    | `warning`     |

**Why.** An index over an unbounded string or `bytes` field is unportable: the DDL fails on SQL Server, needs a prefix length on MySQL and MariaDB, and is inefficient on PostgreSQL. The SQL Server and MySQL providers raise `IncorrectUsageError` when they hit one, so this rule is the build-time warning for the same mismatch.

**Fix.** Give the field a bounded length (`field(max_length=N)`) sized to its domain, or remove it from the index if it does not need to be indexed. A `bytes` field takes no `max_length`, so remove it from the index or declare a sized column for it in a custom database model.

See the [UNBOUNDED_INDEXED_STRING reference](https://docs.proteanhq.com/dev/concepts/protean-check/rules/unbounded-indexed-string/index.md) for the exact scope, limits, and per-engine behaviour.

### UNINDEXED_FILTER_PATH

|              |               |
| ------------ | ------------- |
| **Category** | `persistence` |
| **Level**    | `warning`     |

**Why.** A repository filter on a field with no covering index forces a full table scan on a relational backend. The cost is invisible on small development data and grows with the production table.

**Fix.** Add an index led by this field to the aggregate (`indexes=[Index("field")]`), or suppress the check when the table is small or the query is a one-off, such as admin or reporting access.

A field counts as covered when it is the aggregate's identifier, carries a single-column `unique` constraint, or leads a declared index. Target resolution is conservative: the builder skips a receiver it cannot resolve to an aggregate and does not guess. An unresolved query is therefore a silent miss instead of a false positive.

See the [UNINDEXED_FILTER_PATH reference](https://docs.proteanhq.com/dev/concepts/protean-check/rules/unindexed-filter-path/index.md) for the recognized query surfaces and the resolution rules.

### LOW_POOL_SIZE

|              |               |
| ------------ | ------------- |
| **Category** | `persistence` |
| **Level**    | `warning`     |

Fires when a database provider declares `pool_size` below `5`, unless `PROTEAN_ENV` is `development`, `test` or `testing`. The `memory` provider is skipped, since it holds no connections. `Domain.init()` logs this warning at startup. `protean check` does not report it.

**Why.** A connection pool smaller than the production default starves concurrent requests under load, so operations queue or fail while waiting for a free connection.

**Fix.** Raise the provider's `pool_size` to at least `5` for production workloads.

______________________________________________________________________

## Versioning

### UPCASTER_GAP

|              |              |
| ------------ | ------------ |
| **Category** | `versioning` |
| **Level**    | `warning`    |

**Why.** When a stored payload is at an older version with no upcaster path to the current version, Protean cannot deserialize it at read time.

**Fix.** Add upcasters covering the missing source versions. See [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md).

______________________________________________________________________

## Deprecation

Rules that report elements and fields scheduled for removal. See the [v0.17 migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-17/index.md) for the deprecation timeline.

Deprecation coverage is a release gate

Every active framework-API deprecation is recorded in the declarative registry in `protean._deprecation` (`DEPRECATIONS`). Each framework-API warn site routes through `warn_from_registry` / `deprecated_from_registry`, which read the removal version and replacement advice from the entry. So a framework deprecation cannot warn without being registered. A source-scan test fails if any module uses the low-level `warn_deprecated` / `@deprecated` primitives directly. The one exception is a user-declared deprecated *event*, whose removal comes from the user's event meta instead of the registry. A deprecation may not ship unless it is registered with `detection="runtime"`. Its per-version `DeprecationWarning` detects each use, and the entry records a `reason` for why `protean check` cannot see it. The audit in `tests/ir/test_deprecation_coverage_audit.py` enforces this rule. The audit fails for an entry with `detection="check"`, because no `protean check` rule reads the registry.

### DEPRECATED_ELEMENT

|              |               |
| ------------ | ------------- |
| **Category** | `deprecation` |
| **Level**    | `info`        |

**Why.** A deprecated element is scheduled for removal; code depending on it will break at the removal version.

**Fix.** Migrate to the replacement element before the scheduled removal version.

### DEPRECATED_FIELD

|              |               |
| ------------ | ------------- |
| **Category** | `deprecation` |
| **Level**    | `info`        |

**Why.** A deprecated field is scheduled for removal; code depending on it will break at the removal version.

**Fix.** Migrate to the replacement field before the scheduled removal version.

______________________________________________________________________

## Custom rules

Rules loaded through `[lint].rules` emit findings under the `custom` category by default. See [Writing custom rules](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#writing-custom-rules).
