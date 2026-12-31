# Identity

DDD CQRS ES

Every aggregate and entity in Protean has a unique identity. Protean generates it when the object is constructed, before the object is persisted. Here is how to declare the identifier with a type of its own, choose a different identity type, plug in your own generator, and use natural keys that come from your users.

To learn why Protean generates identity on construction and does not support composite keys, see [Identity](https://docs.proteanhq.com/dev/concepts/foundations/identity/index.md) and the [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md) pattern.

## Declare the identifier

Give the identity a name with a `type` statement, and declare the identifier with `auto(identifier=True)`:

```
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="Sales")

type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str = field(max_length=100)
```

Protean generates a UUID for `customer_id` when you create a `Customer`. Under the default `string` identity type, the UUID is text:

```
In [1]: customer = Customer(name="Jane Doe")

In [2]: customer.to_dict()
Out[2]: {'customer_id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', 'name': 'Jane Doe', '_version': -1}
```

Another aggregate that refers to a customer annotates its field `CustomerId`, as [Refer to another aggregate by its identity](#refer-to-another-aggregate-by-its-identity) shows. UUIDs are globally unique, can be generated without coordination, and are safe to reference across aggregates, events, and bounded contexts.

### When you declare no identifier

An aggregate or entity that declares no identifier gets a field named `id`. Protean adds the field and generates its value the same way:

```
from protean import Aggregate, Domain

domain = Domain(name="Accounts")


class User(Aggregate):
    name: str
```

```
In [1]: user = User(name="John Doe")

In [2]: user.to_dict()
Out[2]: {'name': 'John Doe', 'id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', '_version': -1}
```

An aggregate that declares its own identifier has no added `id`.

Only one identifier per aggregate

Protean does not support composite keys. Declaring more than one field with `identifier=True` raises `NotSupportedError`. If a concept needs two or more attributes to be unique together, model them as a [value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) and give the aggregate a surrogate identity.

______________________________________________________________________

## Change the identity type

Switch the type domain-wide by setting `identity_type` in configuration:

```
# domain.toml
identity_strategy = "uuid"
identity_type = "uuid"          # a uuid.UUID object
```

Supported types are `string`, `uuid`, and `integer`:

| Type      | Generated value                                                               | Use when...                                                     |
| --------- | ----------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `string`  | `"9cf4ddc4-2919-..."`                                                         | You want portability across every adapter                       |
| `uuid`    | `UUID("9cf4ddc4-...")` (a `uuid.UUID` object; stored in a native UUID column) | Your database has a native UUID column (e.g. PostgreSQL)        |
| `integer` | `154702789254628181...`                                                       | Your persistence layer requires integer ids (on SQL, see below) |

The [identity types table](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types) shows the Python value that the identifier holds under each type.

An `integer` identity on a SQL provider cannot use the default `uuid` strategy, as [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) describes.

You can also override the type for a single aggregate without changing the domain default:

```
class Reading(Aggregate):
    reading_id: int = field(identifier=True, default_factory=lambda: uuid.uuid4().int)
    value: str | None = field(max_length=50, default=None)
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
from protean.fields import field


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
    name: str = field(max_length=100)
```

```
In [1]: event = Event(name="launch")

In [2]: event.to_dict()
Out[2]: {'name': 'launch', 'id': 1718139167980, '_version': -1}
```

Make the function return the type you configured. With `identity_type="integer"`, creating an object raises `ValidationError` when the function returns text such as `"abc"`. The [Automatic identity field](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#automatic-identity-field) table lists what each type accepts.

With `identity_strategy="function"` and `identity_type="string"`, `Domain.init()` raises `ConfigurationError` for a concrete aggregate, entity or database-backed projection that relies on the added `id`. Declare the identifier with the longest length your function returns: `id: str = field(identifier=True, max_length=N, default_factory=...)`.

### Per aggregate

To override the default for one aggregate (for example, to create a prefixed key), pass the function as the `default_factory` of the identifier field:

```
import uuid

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Billing")


def invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"


class Invoice(Aggregate):
    invoice_number: str = field(
        identifier=True, max_length=16, default_factory=invoice_number
    )
    customer_name: str = field(max_length=100)
```

```
In [1]: Invoice(customer_name="Acme Corp").to_dict()
Out[1]: {'invoice_number': 'INV-A3F2B9C81D4E', 'customer_name': 'Acme Corp', '_version': -1}
```

Protean calls the factory of the field in place of the domain's strategy. `Invoice` gets prefixed IDs, and every other aggregate in the domain keeps the default UUID strategy.

______________________________________________________________________

## Accept identities from the outside

Not every identifier is generated by your system. When users supply the identity (email addresses, SKUs, tax IDs, tenant-assigned tokens), declare the field by its own type and mark it `identifier=True`:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


class User(Aggregate):
    email: str = field(identifier=True, max_length=254)
    name: str
```

The constructor generates no value for that field. If you construct a `User` without an `email`, Protean raises `ValidationError`:

```
In [1]: User(name="John Doe")
...
ValidationError: {'email': ['is required']}

In [2]: User(email="john@example.com", name="John Doe").to_dict()
Out[2]: {'email': 'john@example.com', 'name': 'John Doe', '_version': -1}
```

Do not use `auto(identifier=True)` for a natural key. When the caller leaves the value out, `auto()` generates one with the configured identity generator, a UUID by default.

### Declare the identifier with `field()`

`field(identifier=True)` declares an identifier that the identity strategy does not generate. Annotate the field `str`, `int` or `uuid.UUID`. A `str` identifier needs a `max_length` on a concrete aggregate, entity or database-backed projection. With no `default_factory`, the caller gives the value. With a `default_factory`, Protean calls the function for each new object that gets no value:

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
    order_id: str = field(identifier=True, max_length=20, default_factory=next_order_id)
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

If the "natural" identifier of a concept can change (an email address being the classic example) then it is not an identity. Treat it as a regular attribute and keep a surrogate identifier declared with `auto(identifier=True)`. See [Identity Should Be Immutable](https://docs.proteanhq.com/dev/concepts/foundations/identity/#identity-should-be-immutable).

______________________________________________________________________

## Refer to another aggregate by its identity

A field often holds the identity of another aggregate, such as the customer who placed an order. Give that identity a name with a `type` statement, and use the name on both sides:

```
from typing import Annotated

from protean import Aggregate, Domain, current_domain
from protean.fields import auto, field

domain = Domain(name="Sales")

type CustomerId = Annotated[str, field(max_length=36)]


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str


class Order(Aggregate):
    customer_id: CustomerId
    total: float = 0.0
```

`CustomerId` is a [shared field type](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#sharing-a-field-type). It states the length once, and `Order.customer_id` shows which aggregate it points to. The field holds only the identity. To read the customer, load it through its repository:

```
def customer_of(order: Order) -> Customer:
    return current_domain.repository_for(Customer).get(order.customer_id)
```

```
In [1]: customer_of(order).name
Out[1]: 'Jane Doe'
```

`repository.get()` raises `ObjectNotFoundError` when no customer has that identity. Protean does not check the identity when you create the order.

The [IR](https://docs.proteanhq.com/dev/reference/ir-specification/#shared-types) lists `CustomerId` once, with `Customer` as its target. A plain `str` field records no target.

______________________________________________________________________

## Add a sequence number

A team can want a running number, such as an entry number or an invoice number, for people to read. Keep the generated identifier, and give the number its own field. `default_factory` names the function that returns the next number, and `unique=True` refuses a number that another record holds:

```
import itertools

from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="Auditing")

_entry_numbers = itertools.count(1)


def next_entry_number() -> int:
    return next(_entry_numbers)


class AuditEntry(Aggregate):
    entry_id: str = auto(identifier=True)
    entry_number: int = field(default_factory=next_entry_number, unique=True)
    message: str = field(max_length=500)
```

```
In [1]: first, second = AuditEntry(message="Signed in"), AuditEntry(message="Signed out")

In [2]: first.entry_number, second.entry_number
Out[2]: (1, 2)
```

An event-sourced aggregate and its entities refuse `unique=True`, so declare the number without it there. See [Enforcing uniqueness](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#enforcing-uniqueness).

The constructor calls the function when it gets no number. The new object holds its identifier and its number before the first save, and an event it raises can carry both.

On an event-sourced aggregate, `_create_new()` calls a function such as `next_entry_number` only for the identifier, so the number starts as `None`. In the factory method, call the function yourself and put the number in the creation event. Set the field from the event in the `@apply` handler.

The counter in the example lives in one process and starts at 1 again after a restart. In production, read the next number from a source every process shares, such as a database sequence. A number that Protean fetched for an object you never save leaves a gap in the sequence.

______________________________________________________________________

## Common errors

The [errors table](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#errors) lists each exception that an identity declaration or setting raises.

______________________________________________________________________

See also

**Concept overview:** [Identity](https://docs.proteanhq.com/dev/concepts/foundations/identity/index.md): Why identity is fundamental to DDD and what makes an identity stable.

**Pattern:** [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md): Why Protean generates identities at construction time.

**Reference:**

- [Identity Reference](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md): All configuration options, strategies, and types.
- [`auto()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto): Options for identifiers that Protean generates.
- [Identifiers declared with `field()`](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifiers-declared-with-field): Rules for identifiers that the caller or your own function supplies.
- [`identity_function` parameter](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#identity_function): Passing a generator to the Domain constructor.
- [Configuration: `identity_strategy`](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy), [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type).

**Related guides:**

- [Fields](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md): Declaring attributes on domain elements.
- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Modeling concepts without identity.
