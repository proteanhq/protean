# Init-time and Runtime Diagnostics

Some failures cannot be caught by static analysis: they depend on what you pass to a runtime accessor, or on calling one before `domain.init()` has run. Protean raises these failures as exceptions, each with a stable **code** alongside its prose message. So an operator or an agent that catches one gets the same machine-readable rationale and fix as a `protean check` finding.

The codes on these exceptions are the `kind = "raise"` codes. They are distinct from the [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md), which lists the `kind = "lint"` codes that `protean check` reports at design time. Both sets are in one registry, `protean.ir.diagnostics`, so a code is a public identifier you can rely on: renaming or removing one is a breaking change.

A few of these failures *are* statically detectable (a duplicate database model, two elements sharing a name). They stay `raise`-only for now. Because both sets share one registry, a future `protean check` rule can report them at design time under the same code.

## Reading a coded exception

A coded exception exposes these attributes:

The domain this example uses

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalogue")


class SomeAggregate(Aggregate):
    name: str | None = field(max_length=50, default=None)


domain.init()
```

```
from protean.exceptions import IncorrectUsageError

try:
    domain.view_for(SomeAggregate)
except IncorrectUsageError as exc:
    print(exc.code)  # "USAGE_NOT_A_PROJECTION"
    print(exc.codes)  # ["USAGE_NOT_A_PROJECTION"]
    print(exc.location)  # "Domain.view_for"
    print(exc.rationale)  # why it fired, from the registry
    print(exc.fix)  # how to fix it, from the registry
```

`code`, `codes`, and `location` survive a pickle round-trip, so the code is intact when an exception crosses the outbox or broker boundary. An exception raised without a code leaves `code`, `location`, `rationale`, and `fix` as `None` and `codes` empty, so existing `raise` sites are unaffected.

One raise can carry more than one code. When several invariants fail together, the single `ValidationError` lists each distinct code once in `codes`. If the failures carry different codes, `code` is `None` because no single one names the failure. With exactly one distinct code, `code` holds it and `rationale`/`fix` resolve from it, even when several invariants failed with that same code.

## Severity levels

Every code here is an `error`: the operation cannot proceed. The lint codes in the fitness-function catalog are mostly advisory `warning` and `info` codes. A lint code at level `error` fails `protean check`.

______________________________________________________________________

## Configuration

Failures resolving configuration or looking up a registered element by name.

### CONFIG_AMBIGUOUS_ELEMENT_NAME

|               |                                                                              |
| ------------- | ---------------------------------------------------------------------------- |
| **Category**  | `configuration`                                                              |
| **Level**     | `error`                                                                      |
| **Exception** | `ConfigurationError`                                                         |
| **Raised by** | `Domain._get_element_by_name`, `DomainValidator.check_unresolved_references` |

**Why.** A short element name that matches more than one registered element cannot be resolved to a single element, so the lookup is ambiguous.

`domain.init()` and `domain.check()` raise this code when a string reference names more than one registered element. Examples are the annotation `geo: "Geo"` for a value object, `part_of="Order"` and `projector_for="Board"`. The error lists each such reference and the qualified names of its matches.

**Fix.** Use the fully qualified name in the lookup or the class keyword, such as `part_of="shop.billing.Order"`. In a field annotation, import the class and name it without quotes. You can also rename one of the colliding elements.

### CONFIG_ELEMENT_NOT_REGISTERED

|               |                                                                              |
| ------------- | ---------------------------------------------------------------------------- |
| **Category**  | `configuration`                                                              |
| **Level**     | `error`                                                                      |
| **Exception** | `ConfigurationError`                                                         |
| **Raised by** | `Domain._get_element_by_name`, `Domain._get_element_by_fully_qualified_name` |

**Why.** Resolving an element by name requires it to be registered with the domain; an unregistered name has nothing to resolve to.

**Fix.** Register the element with the domain before it is looked up, or correct the name to one that is registered.

### CONFIG_EVENT_STORE_NOT_INITIALIZED

|               |                                                              |
| ------------- | ------------------------------------------------------------ |
| **Category**  | `configuration`                                              |
| **Level**     | `error`                                                      |
| **Exception** | `ConfigurationError`                                         |
| **Raised by** | `Domain._require_event_store`, `EventStore._require_adapter` |

**Why.** The event store is wired during `domain.init()`; using it before then leaves the store unset.

**Fix.** Call `domain.init()` before using the event store.

### CONFIG_INVALID_FIELD_DEFAULTS

|               |                                    |
| ------------- | ---------------------------------- |
| **Category**  | `configuration`                    |
| **Level**     | `error`                            |
| **Exception** | `ConfigurationError`               |
| **Raised by** | `Config2._validate_field_defaults` |

**Why.** `field_defaults.sanitize` decides whether `str` fields that leave `sanitize` unset are cleaned. Reading a malformed value as `false` would turn a typo into a silent fail-open, so the value is rejected at load time instead.

**Fix.** Write `[field_defaults]` as a table and give `sanitize` a boolean, one of the strings `true`/`1`/`yes`/`on`/`false`/`0`/`no`/`off`, or the empty string. The empty string reads as false, and `${VAR|}` resolves to it when the variable is unset.

### CONFIG_UNRESOLVED_ENV_VAR

|               |                            |
| ------------- | -------------------------- |
| **Category**  | `configuration`            |
| **Level**     | `error`                    |
| **Exception** | `ConfigurationError`       |
| **Raised by** | `Config2._replace_env_var` |

**Why.** A `${VAR}` placeholder in configuration is substituted from the environment at load time; with the variable unset and no default given, it resolves to nothing.

**Fix.** Set the environment variable in the runtime environment, or give the placeholder a default with `${VAR|default}`.

## Usage

Runtime misuse of an accessor: passing the wrong kind of element, a name string instead of the class, or an unregistered element.

### USAGE_CACHE_BACKED_NO_REPOSITORY

|               |                         |
| ------------- | ----------------------- |
| **Category**  | `usage`                 |
| **Level**     | `error`                 |
| **Exception** | `IncorrectUsageError`   |
| **Raised by** | `Domain.repository_for` |

**Why.** A cache-backed projection is served from a cache, not a provider, so it has no repository.

**Fix.** Use `cache_for()` to write and `view_for()` to read a cache-backed projection; `repository_for()` is for provider-backed elements.

### USAGE_DUPLICATE_DATABASE_MODEL

|               |                            |
| ------------- | -------------------------- |
| **Category**  | `usage`                    |
| **Level**     | `error`                    |
| **Exception** | `IncorrectUsageError`      |
| **Raised by** | `Domain._register_element` |

**Why.** An aggregate maps to one database model per database; registering a second model for the same aggregate and database makes the mapping ambiguous.

**Fix.** Register one database model per aggregate per database, or target a different database on the duplicate model.

### USAGE_ELEMENT_NOT_REGISTERED

|               |                                                                                                                                                                                                                 |
| ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Category**  | `usage`                                                                                                                                                                                                         |
| **Level**     | `error`                                                                                                                                                                                                         |
| **Exception** | `IncorrectUsageError`                                                                                                                                                                                           |
| **Raised by** | `Domain.repository_for`, `Domain.view_for`, `Domain.connection_for`, `Domain.create_snapshot`, `Domain.create_snapshots`, building an element instance, dispatching to a handler, subscriber or process manager |

**Why.** A runtime accessor resolves the element it is given against the registry; an unregistered element, or a name string instead of the class, has no entry to resolve. Building an aggregate, entity, value object, command, event, query, projection, process manager, domain service or application service that no domain holds raises this code too. So does building or dispatching to a class that a domain registered after `init()`, until the next `init()`.

**Fix.** Register the element with the domain first. Then pass the registered element class to the accessor. For a class registered after `init()`, call `init()` again.

### USAGE_ENRICHER_NOT_CALLABLE

|               |                                                                                                            |
| ------------- | ---------------------------------------------------------------------------------------------------------- |
| **Category**  | `usage`                                                                                                    |
| **Level**     | `error`                                                                                                    |
| **Exception** | `IncorrectUsageError`                                                                                      |
| **Raised by** | `Domain.register_event_enricher`, `Domain.register_command_enricher`, `Domain.register_aggregate_enricher` |

**Why.** An enricher is invoked to augment a message or aggregate, so it has to be callable; a non-callable value cannot be invoked.

**Fix.** Register a callable (a function or a callable object) as the enricher.

### USAGE_NOT_A_PROJECTION

|               |                                            |
| ------------- | ------------------------------------------ |
| **Category**  | `usage`                                    |
| **Level**     | `error`                                    |
| **Exception** | `IncorrectUsageError`                      |
| **Raised by** | `Domain.view_for`, `Domain.connection_for` |

**Why.** `view_for` and `connection_for` operate on projections; an element of another type has no read view or projection connection.

**Fix.** Call the accessor with a projection, or use the accessor that matches the element's type.

### USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE

|               |                                  |
| ------------- | -------------------------------- |
| **Category**  | `usage`                          |
| **Level**     | `error`                          |
| **Exception** | `IncorrectUsageError`            |
| **Raised by** | `Domain.register`, `Domain.init` |

**Why.** An event-sourced aggregate is loaded and saved through an event-sourced repository, so a standard repository registered for it would never be used. With a class `part_of`, the registration raises when the aggregate is already event sourced. `domain.init()` checks every registered repository again, which covers a string `part_of` and a repository registered before its aggregate.

**Fix.** Declare the repository as a subclass of `EventSourcedRepository`: `class <Repository>(EventSourcedRepository, part_of=<Aggregate>)`.

### USAGE_UNKNOWN_ELEMENT_TYPE

|               |                       |
| ------------- | --------------------- |
| **Category**  | `usage`               |
| **Level**     | `error`               |
| **Exception** | `IncorrectUsageError` |
| **Raised by** | `Domain.factory_for`  |

**Why.** The domain builds elements through a fixed set of type factories; a type outside that set has no factory to build it.

**Fix.** Use one of the supported domain element types.

## Unsupported

An operation the framework does not support for the element it was given.

### UNSUPPORTED_ELEMENT_CLASS

|               |                                                                                   |
| ------------- | --------------------------------------------------------------------------------- |
| **Category**  | `unsupported`                                                                     |
| **Level**     | `error`                                                                           |
| **Exception** | `NotSupportedError`                                                               |
| **Raised by** | `Domain.register`, `Domain.init`, a class statement that gives the class a domain |

**Why.** Only classes carrying a domain `element_type` can be registered; a plain class has no element type for the domain to register. A class also raises when its body sets an `element_type` and the class does not subclass the base of that kind.

**Fix.** Declare the class on the base of its element kind, as in `class Order(Aggregate):`, and set no `element_type` in the class body.

## Invariants

A business rule declared with `@invariant.pre` or `@invariant.post` did not hold at runtime. The `ValidationError` still carries its errors dict; it also carries the code below, or the code you passed as `@invariant.post(code=...)`. When several invariants fail together, `codes` lists each distinct code once.

The registry holds no entry for a code you define, so `rationale` and `fix` are `None` for it. The errors dict keeps the keys that the invariant raised. By convention, `_entity` holds the messages that apply to a whole aggregate, entity or value object. A domain service can use a key of its own, such as `_service`.

### INVARIANT_PRE_FAILED

|               |                                                                |
| ------------- | -------------------------------------------------------------- |
| **Category**  | `invariants`                                                   |
| **Level**     | `error`                                                        |
| **Exception** | `ValidationError`                                              |
| **Raised by** | an aggregate, entity, or domain service `@invariant.pre` check |

**Why.** An `@invariant.pre` guards the state required before an aggregate, entity, or domain service is changed or run; the change was attempted while that guard did not hold. An entity's guard runs once an aggregate holds the entity.

**Fix.** Satisfy the pre-condition first, or catch the `ValidationError` and correct the input. The error messages name what failed.

### INVARIANT_POST_FAILED

|               |                                                                 |
| ------------- | --------------------------------------------------------------- |
| **Category**  | `invariants`                                                    |
| **Level**     | `error`                                                         |
| **Exception** | `ValidationError`                                               |
| **Raised by** | an aggregate, entity, or domain service `@invariant.post` check |

**Why.** An `@invariant.post` states a condition that must hold once an aggregate, entity, or domain service is built, changed, or run; the resulting state broke that condition. An entity's condition is checked once an aggregate holds the entity.

**Fix.** Correct the state so the post-condition holds, or catch the `ValidationError`. The error messages name what failed.

### VALUE_OBJECT_INVARIANT_FAILED

|               |                                                |
| ------------- | ---------------------------------------------- |
| **Category**  | `invariants`                                   |
| **Level**     | `error`                                        |
| **Exception** | `ValidationError`                              |
| **Raised by** | a value object invariant check at construction |

**Why.** A value object validates its invariants at construction and is immutable afterward; the values it was built from broke one of those invariants.

**Fix.** Build the value object from values that satisfy its invariants, or catch the `ValidationError`. The error messages name what failed.
