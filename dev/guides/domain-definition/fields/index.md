# Fields

DDD CQRS ES

Fields are the attributes you declare on aggregates, entities, value objects, commands, and events. They define what data an element carries, which values are valid, how defaults are supplied, and how relationships are expressed.

Here is the everyday work of **putting fields on a domain element**: picking the right type, making a field required, giving it a default, constraining its values, and hooking up relationships. For the full list of field types and every argument they accept, see the [Fields Reference](https://docs.proteanhq.com/dev/reference/fields/index.md).

## Declaring a field

Fields are declared inside a domain element. An annotation states the type, and `field()` states the rules:

```
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalogue")


def utc_now():
    return datetime.now(UTC)


class Product(Aggregate):
    name: str = field(max_length=100)
    price: float | None = field(min_value=0, default=None)
    created_at: datetime = field(default_factory=utc_now)
```

`field()` also sets a default:

```
from datetime import date

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Customer(Aggregate):
    name: str = field()
    born_on: date
    nickname: str | None = None
    loyalty_points: int = 0
    tags: list[str] = field(default_factory=list)
```

`name` and `born_on` are required. `nickname` and `loyalty_points` take their defaults, and `default_factory=list` gives each `Customer` its own list. `field()` also takes rule keywords, such as `max_length`. See [Rule keywords on `field()`](https://docs.proteanhq.com/dev/reference/fields/arguments/#rule-keywords-on-field).

See [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md) for the rules on annotations and the types a field can hold.

______________________________________________________________________

## Choosing a field type

Protean groups field types into three families. Pick from the family that matches the shape of the data you're modeling:

| You need to store...                                  | Use a...                                                                                         |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| A primitive value (string, number, date, boolean, id) | [Simple field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md)           |
| A list, dict, or embedded value object                | [Container field](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md)     |
| A relationship to another entity or aggregate         | [Association field](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md) |

A typical aggregate uses all three:

```
from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Ordering")


def utc_now():
    return datetime.now(UTC)


class Order(Aggregate):
    customer_name: str = field(max_length=100)  # simple
    placed_at: datetime = field(default_factory=utc_now)  # simple
    tags: list[str] = field(default_factory=list)  # container
    items: list["LineItem"] = field(default_factory=list)  # association


class LineItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1, default=1)
    price: float | None = field(min_value=0, default=None)
```

Lifecycle state gets its own type. Annotate the field with an `Enum`, and pass `transitions` to `field()` when the value must move through a defined state machine. See the [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md) guide for patterns like `atomic_change` and event-sourced flows.

______________________________________________________________________

## Required and optional fields

A field with no default is required, unless it is an `auto()` field, a `timestamp()` field or a field with `init=False`. `email: str` declares a required field:

```
class Customer(Aggregate):
    email: str
    name: str | None = field(max_length=100, default=None)
```

When you build a `Customer` without an email, Protean raises a `ValidationError`. Its `messages` dict names the offending field:

```
In [1]: Customer(name="Jane Doe")
...
ValidationError: {'email': ['is required']}
```

A default makes a field optional. `name` takes `None` when the caller leaves it out, because its annotation accepts `None` and its default is `None`. The annotation alone does not make a field optional: `name: str | None` with no default is required, and the caller can pass `None`.

The annotation and the default also decide whether a field accepts an empty value:

| Declaration                                     | Empty value                               |
| ----------------------------------------------- | ----------------------------------------- |
| `body: str`                                     | Refuses `""`, with or without a default   |
| \`notes: str                                    | None = None\`                             |
| `slots: list[str]`                              | Refuses `[]`, and refuses `""` as an item |
| `tags: list[str] = field(default_factory=list)` | Accepts `[]`                              |

A `set` or `dict` field follows the same rule as a `list` field. When an empty value is valid for a required field, declare it with `field(min_length=0)`, as in `caption: str = field(min_length=0)`.

To accept `None` and refuse `""`, give an optional `str` field a `min_length` of 1:

```
class Customer(Aggregate):
    name: str
    nickname: str | None = field(default=None, min_length=1)
```

```
In [1]: Customer(name="Jane Doe", nickname="")
...
ValidationError: {'nickname': ['String should have at least 1 character']}
```

See [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style) for the full rule.

Protean generates a value for an `auto()` field, and for the `id` field it adds to an aggregate or entity that declares no identifier. An identifier declared with `field(identifier=True)` is required unless it has a `default_factory`, and it cannot have a `default`. See [Identity](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md) for how identity generation is configured.

______________________________________________________________________

## Setting defaults

A field takes a literal value as its default. `field()` takes a callable as `default_factory`. Pass the callable itself, so that Protean can call it at construction time:

```
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shopping")


def _utc_now():
    return datetime.now(UTC)


class ShoppingCart(Aggregate):
    created_at: datetime = field(default_factory=_utc_now)
    currency: str = "USD"
```

A list or dict default needs a function

Each instance needs its own list, so pass the function that builds one, as in `tags: list[str] = field(default_factory=list)`. Use `default_factory=dict` for a `dict` field. A list or dict as the default, such as `= []` or `field(default={})`, raises `IncorrectUsageError` at class creation.

When a default needs to reference other field values (e.g. `total = subtotal * (1 + tax_rate)`), compute it in a [named factory classmethod](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#defaults-from-other-fields) rather than in `field()`.

Protean never calls a `default`. A function, method, class or `functools.partial` as `default` raises `IncorrectUsageError` at class creation. See [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style).

______________________________________________________________________

## Constraining values

Most field types accept constraints as arguments. The common ones:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Marketplace")


class Listing(Aggregate):
    # length bounds
    title: str | None = field(max_length=200, min_length=3, default=None)
    # numeric bounds
    priority: int | None = field(min_value=1, max_value=5, default=None)
    discount: float | None = field(min_value=0, max_value=1, default=None)
    # enumerated
    status: str | None = field(choices=["DRAFT", "PUBLISHED", "SOLD"], default=None)
```

Annotate the field with an `Enum` when the set of values is reused across the domain. See the [Arguments reference](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md) for the full list of options.

### Sharing a field type

A `type` statement declares rules that several fields share. Annotate each field with the type it declares:

```
from typing import Annotated

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")

type Email = Annotated[str, field(max_length=254)]


class Customer(Aggregate):
    email: Email
    billing_email: Email | None = None


class Supplier(Aggregate):
    contact_email: Email = field(unique=True)
```

Each field that uses `Email` refuses a value over 254 characters. A field adds its own options in its own `field()`, as `contact_email` adds `unique=True`. A shared type cannot set an option that describes one field, such as `identifier`, `unique` or `default`. See [Shared field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) for how the options combine.

### Enforcing uniqueness

Add `unique=True` to require that no two aggregates share the same value for a field. Uniqueness is enforced by the underlying persistence store when the aggregate is saved:

```
class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=100, default=None)
```

An event-sourced aggregate cannot declare `unique=True` on a field other than its identifier. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) for the reason.

A concrete aggregate, entity or projection cannot declare `unique=True` on a field that can hold a dict, a list or a set. For a dict, hold the keys that must be unique in a value object. Do the same for a list with a fixed number of parts. Every field of that value object that is not `@computed` must refuse `None` and hold one plain value. To refuse a repeated member of a list or a set, store one record per member with a composite unique index. [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) shows both.

For multi-field uniqueness, conditional (partial) uniqueness, or non-unique indexes that speed up queries, declare an [index on the aggregate](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) instead. Protean raises `IncorrectUsageError` for `Index(..., unique=True)` on an event-sourced aggregate or its entities. See [Indexes on event-sourced aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/#indexes-on-event-sourced-aggregates).

______________________________________________________________________

## Storing a computed value

Use `@computed` when Protean should work a value out from other fields and also store it, so that you can query it. Annotate the type the method returns:

```
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import computed, field

domain = Domain(name="Store")


class OrderItem(Entity, part_of="Order"):
    price: Decimal
    quantity: int


class Order(Aggregate):
    customer: str = field(max_length=100)
    items: list[OrderItem] = field(default_factory=list)

    @computed
    def total(self) -> Decimal:
        return sum((item.price * item.quantity for item in self.items), Decimal(0))
```

You read `order.total` with no call. Protean runs the method on every read, so the total changes as soon as you add an item:

```
In [1]: order = Order(
   ...:     customer="Ann", items=[OrderItem(price=Decimal("5"), quantity=2)]
   ...: )

In [2]: order.total
Out[2]: Decimal('10')

In [3]: order.items.append(OrderItem(price=Decimal("7.50"), quantity=1))

In [4]: order.total
Out[4]: Decimal('17.50')
```

`to_dict()` includes the total. A save writes it to a column of its own, so you can filter on it, as in `repo.query.filter(total__gt=100)`. A load ignores the stored total and computes the value again.

You cannot set a computed value. `Order(customer="Ann", total=10)` raises `ValidationError`, and `order.total = 10` raises `InvalidOperationError`.

An event records what happened, so an event class refuses `@computed`. Declare the method with `@property` there, or give the event a field and fill it when you raise the event. When the value does not need a column, use `@property` on any element.

See [Computed fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) for the rules on the method and its return type.

______________________________________________________________________

## Adding custom validation

For single-field format checks that go beyond length or numeric bounds (email addresses, phone numbers, SKUs) pass a callable to `validators`:

```
from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="Staffing")


class EmailDomainValidator:
    def __init__(self, allowed_domain: str):
        self.allowed_domain = allowed_domain

    def __call__(self, value: str) -> None:
        if not value.endswith(f"@{self.allowed_domain}"):
            raise ValidationError(f"Email does not belong to {self.allowed_domain}")


class Employee(Aggregate):
    email: str | None = field(
        validators=[EmailDomainValidator("mydomain.com")], default=None
    )
```

Validators run on every assignment and raise `ValidationError` if the value is rejected. Empty values (`None`, `""`, and empty collections) skip validators, so an optional field left unset is never validated and your validators do not need to be `None`-aware.

Single field vs. cross-field rules

Use `validators` when the rule involves **one field in isolation**. When a rule spans multiple fields ("shipping date must be after order date", "balance cannot go negative for USD") express it as an [invariant](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md) on the aggregate or value object instead.

______________________________________________________________________

## Expressing relationships

Associations connect aggregates to the entities they own. The annotation names the child entity and states how many of them the aggregate holds:

- `comments: list[Comment] = field(default_factory=list)`: The aggregate owns zero or more child entities.
- `comments: list[Comment]`: The aggregate owns one or more child entities.
- `shipment: Shipment | None = None`: The aggregate owns at most one child entity.
- `shipment: Shipment`: The aggregate owns exactly one child entity.

The child declares no link to its parent. Protean adds the parent object and a field with the parent's identity, such as `post` and `post_id` on `Comment`.

```
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Publishing")


class Post(Aggregate):
    title: str = field(max_length=200)
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
```

Aggregates never reference each other directly. Cross-aggregate links are modeled as fields that hold the other aggregate's identity. See [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) for the full treatment, including bidirectional navigation, `via`, and shadow fields.

______________________________________________________________________

## Embedding value objects

When a group of fields always travels together and represents a single concept (money, an address, a coordinate), promote them to a [value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) and embed it by naming it in the annotation:

```
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Banking")


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: float = field(min_value=0)


class Account(Aggregate):
    owner: str = field(max_length=100)
    balance: Money | None = None
```

You pass the value as a `Money(...)` instance. The database stores it as one column per inner field (`balance_currency`, `balance_amount`). A keyword with a column name, such as `balance_currency="USD"`, raises a `ValidationError`.

______________________________________________________________________

## Mapping to a different storage name

Declare the name in a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) when the persisted column or document key needs to differ from the Python attribute name, typically when matching an existing database schema:

```
class Person(Aggregate):
    name: str
    email: str | None = None


class PersonMemoryModel(DatabaseModel, part_of=Person, database_type="memory"):
    name = "full_name"
```

The attribute on the aggregate stays `name`, but the persisted field is `full_name`. Domain code reads and writes `person.name`. `attributes()` lists the field as `name`, and `PersonMemoryModel.stored_names()` gives its stored name.

______________________________________________________________________

## Deprecating a field

Mark a field as deprecated before you remove it. `since` is the version of your application that deprecates the field, and `removal` is the version that will remove it:

```
class Customer(Aggregate):
    email: str = field(max_length=254)
    phone: str | None = field(max_length=20, default=None)
    fax: str | None = field(
        max_length=20, deprecated={"since": "2.1", "removal": "2.3"}, default=None
    )
```

Write both versions as strings. `removal` is optional, and `deprecated="2.1"` is the short form for a field with no removal version. The field keeps working, so existing code can read and write `fax`.

[`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md) reports the field as `DEPRECATED_FIELD`:

```
$ protean check --domain accounts.py --level info
...
    · DEPRECATED_FIELD: Field `Customer.fax` is deprecated since v2.1, scheduled
for removal in v2.3
```

The finding has the `info` level. It fails the check only when [`[lint].level`](https://docs.proteanhq.com/dev/reference/configuration/#lint) is `"info"`. [Compatibility Checking](https://docs.proteanhq.com/dev/reference/compatibility/index.md) describes how a removal at or after the `removal` version counts as expected. To retire an event, see [Evolving Events](https://docs.proteanhq.com/dev/guides/evolving-events/#deprecate-and-supersede-an-old-event).

______________________________________________________________________

## Introspecting fields

To see what's declared on an element (during debugging, or inside a custom behaviour) use the helpers in `protean.utils.reflection`:

```
In [1]: from protean.utils.reflection import declared_fields

In [2]: list(declared_fields(Post))
Out[2]: ['title', 'comments', 'id']
```

`attributes()` lists the stored attributes. On a child entity, it includes the link that Protean adds, such as `post_id` on `Comment`.

______________________________________________________________________

## Common errors

| Exception             | When it occurs                                                                                                                                                                                                                                                                                                                                                                                                                     |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | A required field is missing or empty, a length/numeric bound is violated, or a value isn't in the declared `choices`. Contains a `messages` dict keyed by field name.                                                                                                                                                                                                                                                              |
| `ValidationError`     | A custom `validators` callable raises it. The message from the validator is preserved.                                                                                                                                                                                                                                                                                                                                             |
| `ValidationError`     | A `unique` field collides with an existing record at persistence time.                                                                                                                                                                                                                                                                                                                                                             |
| `IncorrectUsageError` | A field declared inside a value object is marked `unique=True` or `identifier=True`, value objects have no concept of identity.                                                                                                                                                                                                                                                                                                    |
| `IncorrectUsageError` | A concrete aggregate, entity or projection declares `unique=True` on a field that can hold a dict, a list or a set. Raised at `domain.init()`. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique).                                                                                                                                                                                                  |
| `IncorrectUsageError` | A concrete aggregate, entity or projection declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. Raised at `domain.init()`. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). |
| `IncorrectUsageError` | A `field()` call has no type annotation, or an annotation that takes no `field()`, such as an aggregate class. The message names the field. See [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style).                                                                                                                                                                              |
| `ConfigurationError`  | `domain.init()` finds a field annotation that names a class it cannot find, such as `"Addres"`. The message names the element, the field and the class name.                                                                                                                                                                                                                                                                       |
| `IncorrectUsageError` | A `field()` rule keyword does not fit the annotated type, such as `max_value` on a `bool`. A field also raises it for `min_value` with `greater_than`, `max_value` with `less_than`, or a `pattern` that does not compile. See [Rule keywords on `field()`](https://docs.proteanhq.com/dev/reference/fields/arguments/#rule-keywords-on-field).                                                                                    |

______________________________________________________________________

See also

**Reference:**

- [Fields Overview](https://docs.proteanhq.com/dev/reference/fields/index.md): All field types and options.
- [Common Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md): `default`, `choices`, `unique`, `validators`, and more.
- [Simple Fields](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md), [Container Fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md), [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md), Per-type specs.

**Related guides:**

- [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md): Child entities, `via`, and shadow fields.
- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Immutable, attribute-identified types.
- [Validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md) and [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md), Single-field vs. cross-field rules.
- [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md): Enforced lifecycle states on an `Enum` field with `transitions`.

**Explanation:**

- [Field system internals](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md): How Protean resolves field declarations and integrates with Pydantic.
