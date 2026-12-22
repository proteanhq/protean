# Identity

DDD CQRS ES

Every aggregate and entity in Protean has a unique identity that is generated at construction time, before the object is ever persisted. Every aggregate and entity needs an identity, and Protean gives it one without being asked. Here is how to accept that default, name the identifier field, choose a different type, plug in your own generator, and use natural keys that come from your users.

To learn why Protean generates identity on construction and does not support composite keys, see [Identity](https://docs.proteanhq.com/dev/concepts/foundations/identity/index.md) and the [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md) pattern.

## Accept the defaults

If you don't declare an identifier field, Protean adds one for you. It's a field named `id` that holds a generated UUID. Under the default `string` identity type, the UUID is text:

```
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Sales")


class Customer(Aggregate):
    name: String(max_length=100, required=True)
```

```
In [1]: customer = Customer(name="Jane Doe")

In [2]: customer.to_dict()
Out[2]: {'name': 'Jane Doe', 'id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', '_version': -1}
```

This is the right choice for most aggregates: UUIDs are globally unique, can be generated without coordination, and are safe to reference across aggregates, events, and bounded contexts.

______________________________________________________________________

## Name the identifier field

When you want the identifier to have a domain-meaningful name, declare it explicitly with `Auto(identifier=True)`:

```
from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain(name="Accounts")


class User(Aggregate):
    user_id: Auto(identifier=True)
    name: String(required=True)
```

```
In [1]: user = User(name="John Doe")

In [2]: user.to_dict()
Out[2]: {'user_id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', 'name': 'John Doe', '_version': -1}
```

The default `id` field is dropped once you declare your own identifier.

Only one identifier per aggregate

Protean does not support composite keys. Declaring more than one field with `identifier=True` raises `NotSupportedError`. If a concept needs two or more attributes to be unique together, model them as a [value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) and give the aggregate a surrogate identity.

______________________________________________________________________

## Change the identity type

Identities are strings by default. Switch the type domain-wide by setting `identity_type` in configuration:

```
# domain.toml
identity_strategy = "uuid"
identity_type = "uuid"          # a uuid.UUID object
```

Supported types are `string`, `uuid`, and `integer`:

| Type               | Generated value                                                               | Use when...                                                     |
| ------------------ | ----------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `string` (default) | `"9cf4ddc4-2919-..."`                                                         | You want portability across every adapter                       |
| `uuid`             | `UUID("9cf4ddc4-...")` (a `uuid.UUID` object; stored in a native UUID column) | Your database has a native UUID column (e.g. PostgreSQL)        |
| `integer`          | `154702789254628181...`                                                       | Your persistence layer requires integer ids (on SQL, see below) |

Under the `uuid` type, the added `id` and an `auto()` field annotated `uuid.UUID` hold a `uuid.UUID` object. An `auto()` field annotated `str`, an `Auto` field and an `Identifier` field hold the UUID's text. `to_dict()` writes the text.

For the added `id`, you can pass the object or its text to the constructor and to a repository's `get()`. Compare the identity with a `UUID` or with `str(customer.id)`. An `auto()` field annotated `str` takes text in the constructor.

The added `id` takes its form from the active domain's `identity_type` when Protean builds the object. Build and load objects inside `domain.domain_context()`. Outside a domain context, the added `id` keeps the value it is given.

An `integer` identity under the default `uuid` strategy is a 128-bit number. The memory provider holds it, and Elasticsearch stores it as a string. On a SQL provider no integer column holds it, so `Domain.init()` raises `ConfigurationError`. There, pair `integer` with `identity_strategy = "function"` or with `Auto(increment=True)`. See the note under [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type).

You can also override the type for a single aggregate without changing the domain default:

```
class Reading(Aggregate):
    reading_id: Auto(identifier=True, identity_type="integer")
    value: String(max_length=50)
```

See [`identity_strategy`](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy) and [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) in Configuration for the complete listing.

______________________________________________________________________

## Use a custom identity function

If UUIDs don't fit because you need epoch-millisecond IDs, snowflake IDs, a prefixed business key, or anything else, switch the strategy to `function` and supply a callable.

### At the domain level

Set the strategy in config and pass `identity_function=` when constructing the domain. Every aggregate in the domain will use this function:

```
import time

from protean import Aggregate, Domain
from protean.fields import String


def epoch_ms_id() -> int:
    return int(time.time() * 1000)


domain = Domain(
    name="Launches",
    config={
        "identity_strategy": "function",
        "identity_type": "integer",
    },
    identity_function=epoch_ms_id,
)


class Event(Aggregate):
    name: String(max_length=100, required=True)
```

```
In [1]: event = Event(name="launch")

In [2]: event.to_dict()
Out[2]: {'name': 'launch', 'id': 1718139167980, '_version': -1}
```

Protean does not check the function's return value against `identity_type`. Make the function return the type you configured: a function that returns a string while `identity_type="integer"` gives the aggregate a string `id`.

### Per aggregate

To override the default for one aggregate (for example, to create a prefixed key), set the strategy and function directly on the field:

```
import uuid

from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain(name="Billing")


def invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"


class Invoice(Aggregate):
    invoice_number: Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=invoice_number,
        identity_type="string",
    )
    customer_name: String(max_length=100, required=True)
```

```
In [1]: Invoice(customer_name="Acme Corp").to_dict()
Out[1]: {'invoice_number': 'INV-A3F2B9C81D4E', 'customer_name': 'Acme Corp', '_version': -1}
```

Field-level settings take precedence over domain configuration, so this `Invoice` generates prefixed IDs while every other aggregate in the domain keeps the default UUID strategy.

______________________________________________________________________

## Accept identities from the outside

Not every identifier is generated by your system. When users supply the identity (email addresses, SKUs, tax IDs, tenant-assigned tokens), declare the field by its own type and mark it `identifier=True`:

```
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Accounts")


class User(Aggregate):
    email: String(identifier=True, required=True, max_length=254)
    name: String(required=True)
```

The constructor generates no value for that field. If you construct a `User` without an `email`, Protean raises `ValidationError`:

```
In [1]: User(name="John Doe")
...
ValidationError: {'email': ['is required']}

In [2]: User(email="john@example.com", name="John Doe").to_dict()
Out[2]: {'email': 'john@example.com', 'name': 'John Doe', '_version': -1}
```

Do not use `Identifier(identifier=True)` for a natural key. That field behaves like `Auto`: leave the value out and Protean generates one with the configured identity generator, a UUID by default.

`User._create_new()` still generates an `email` with the configured identity generator when it gets none. Declare the key with `field()` when the factory must refuse a missing value as well.

### Declare the identifier with `field()`

The annotation form declares the identifier with `field(identifier=True)`. Annotate the field `str`, `int` or `uuid.UUID`. With no `default_factory`, the caller gives the value. With a `default_factory`, Protean calls the function for each new object that gets no value:

```
import itertools

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")

_order_numbers = itertools.count(1)


def next_order_id() -> str:
    return f"A-{next(_order_numbers)}"


class Customer(Aggregate):
    email: str = field(identifier=True, max_length=254)
    name: str


class Order(Aggregate):
    order_id: str = field(identifier=True, default_factory=next_order_id)
    total: float = 0.0
```

```
In [1]: Customer(email="jane@example.com", name="Jane Doe").to_dict()
Out[1]: {'email': 'jane@example.com', 'name': 'Jane Doe', '_version': -1}

In [2]: Customer(name="Jane Doe")
...
ValidationError: {'email': ['is required']}

In [3]: Order().order_id, Order().order_id, Order(order_id="X-9").order_id
Out[3]: ('A-1', 'A-2', 'X-9')
```

`Customer._create_new()` raises the same `ValidationError` when it gets no `email`. The identifier takes no `default`, because a default gives every object the same identity.

Natural keys are rarely stable

If the "natural" identifier of a concept can change (an email address being the classic example) then it is not an identity. Treat it as a regular attribute and keep a surrogate `Auto` identifier. See [Identity Should Be Immutable](https://docs.proteanhq.com/dev/concepts/foundations/identity/#identity-should-be-immutable).

______________________________________________________________________

## Let the database generate the id

Some teams prefer auto-incrementing integer IDs generated by the database itself. Set `increment=True` on the `Auto` field. The value is left unset at construction time and assigned on persistence:

```
class AuditEntry(Aggregate):
    entry_id: Auto(identifier=True, increment=True, identity_type="integer")
    message: String(max_length=500, required=True)
```

This only works when:

- The underlying adapter supports auto-incrementing columns (e.g. PostgreSQL, SQLite).
- The database schema declares the column as `SERIAL`, `AUTOINCREMENT`, or equivalent. Protean does not create the sequence for you.

Because the id isn't available until the aggregate is saved, this mode trades away the "identity at creation" guarantee. When you persist the aggregate with `repository.add()`, the repository writes the generated id back onto the same instance. You can then reference or re-fetch the aggregate by that id. This holds whether the add runs on its own or inside a `UnitOfWork`. Prefer `uuid` or a custom function unless you have a strong reason to defer identity generation to the database.

An event's stream name includes the aggregate's id. So an aggregate with a database-generated id cannot raise an event before its first save. `raise_()` raises `InvalidOperationError`, and the aggregate keeps no event. Save the aggregate with `repository.add()` first, then raise the event and save again:

```
# fragment
class EntryRecorded(Event, part_of=AuditEntry):
    entry_id: Integer()
    message: String()


repo = domain.repository_for(AuditEntry)
entry = AuditEntry(message="Signed in")
repo.add(entry)  # the database assigns entry.entry_id

entry.raise_(EntryRecorded(entry_id=entry.entry_id, message=entry.message))
repo.add(entry)
```

An aggregate that needs an event at creation, such as one raised in a factory method, should generate its id with `uuid` or a custom function instead. An event-sourced aggregate gets the id from no database, so it must generate its id the same way.

On the memory and SQL databases, fact events need no change. The repository raises a fact event after the database save, and these databases set the id on the aggregate during that save.

______________________________________________________________________

## Common errors

| Exception               | When it occurs                                                                                                                                                                                                                                                                                 |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NotSupportedError`     | Two or more fields on the same aggregate are declared `identifier=True`, or a projection declares an identifier under a base that holds the added `id`. Protean supports one identifier field per element. Enforce uniqueness across several attributes in the repository or a domain service. |
| `ValidationError`       | The constructor gets no value for an identifier that generates none, such as `String(identifier=True, required=True)` or `field(identifier=True)` with no `default_factory`. `_create_new()` raises it for the `field()` form only.                                                            |
| `IncorrectUsageError`   | A `field(identifier=True)` identifier is annotated with a type other than `str`, `int` or `uuid.UUID`, accepts `None`, or sets a `default`. Raised when the class is created.                                                                                                                  |
| `IncorrectUsageError`   | An aggregate, an entity or a projection declares a field named `id` without `identifier=True`. Mark `id` with `identifier=True`, or rename the field. Raised when the class is created.                                                                                                        |
| `InvalidOperationError` | An aggregate with `increment=True` on its identifier raises an event before its first save. An event-sourced aggregate with `increment=True` raises it whenever no id was passed to the constructor.                                                                                           |
| `ConfigurationError`    | `identity_strategy="function"` is configured but no `identity_function` was passed to `Domain(...)` or `Auto(...)`.                                                                                                                                                                            |
| `ConfigurationError`    | `Domain(...)` gets an `identity_function`, but the domain's `identity_strategy` is not `"function"` and no `Auto` field sets `identity_strategy="function"` without a function, default or `increment=True` of its own. Raised by `Domain.init()`.                                             |
| `ConfigurationError`    | An unknown `identity_strategy` or `identity_type` value is set in configuration.                                                                                                                                                                                                               |
| `ConfigurationError`    | On a SQL provider, a generated identifier gets an `integer` identity under the `uuid` strategy. Raised by `Domain.init()`.                                                                                                                                                                     |

______________________________________________________________________

See also

**Concept overview:** [Identity](https://docs.proteanhq.com/dev/concepts/foundations/identity/index.md): Why identity is fundamental to DDD and what makes an identity stable.

**Pattern:** [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md): Why Protean generates identities at construction time.

**Reference:**

- [Identity Reference](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md): All configuration options, strategies, and types.
- [`Auto` field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto): Options for auto-generated identifiers.
- [`Identifier` field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#identifier): Options for user-supplied identifiers.
- [`identity_function` parameter](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#identity_function): Passing a generator to the Domain constructor.
- [Configuration: `identity_strategy`](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy), [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type).

**Related guides:**

- [Fields](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md): Declaring attributes on domain elements.
- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Modeling concepts without identity.
