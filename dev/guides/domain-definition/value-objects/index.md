# Value Objects

DDD CQRS ES

Here is how to define a value object, embed it in an aggregate, check its rules and replace its fields. To learn what a value object is and how two of them compare, see [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md).

## Define a value object

Subclass `ValueObject`, declare its fields, and attach a validator for the rules of a single field. An email address has rules like these:

- It has an @ symbol.
- The part before the @ symbol holds only accepted characters, such as `.` or `_`.
- A valid domain follows the @ symbol.
- The domain is on the list of accepted domains, if you define one.
- The address has at most 254 characters.

`EmailValidator` checks the shape of the address, and `max_length` limits its length:

```
from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class EmailValidator:
    def __init__(self):
        self.error = "Invalid email address"

    def __call__(self, value):
        """Business rules of Email address"""
        if (
            # should contain one "@" symbol
            value.count("@") != 1
            or value.startswith(("@", "."))
            or value.endswith(("@", "."))
            or value in ["..", ".@", "@."]
            or len(value.split("@")[0]) > 64
            or any(len(label) > 63 for label in value.split("@")[1].split("."))
            or not all(
                label[0].isalnum()
                and label[-1].isalnum()
                and all(c.isalnum() or c == "-" for c in label)
                for label in value.split("@")[1].split(".")
            )
            or not all(c.isprintable() and not c.isspace() for c in value)
        ):
            raise ValidationError(self.error)


class Email(ValueObject):
    """An email address value object, with two identified parts:
    * local_part
    * domain_part
    """

    # This is the external facing data attribute
    address: str = field(max_length=254, validators=[EmailValidator()])


class User(Aggregate):
    email: Email | None = None
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)
```

An invalid email address raises a `ValidationError`:

```
In [1]: Email(address="john.doe@gmail.com")
Out[1]: <Email: Email object ({'address': 'john.doe@gmail.com'})>

In [2]: Email(address="john.doegmail.com")
...
ValidationError: {'address': ['Invalid email address']}
```

Note

This validator is an example. In an application, validate an email address with a [regex](https://emailregex.com/).

The [`ValueObject`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#value-object) reference lists each option the class statement accepts.

## Embed a value object

Name the value object class in the annotation of an aggregate or entity field:

```
from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class EmailValidator:
    def __init__(self):
        self.error = "Invalid email address"

    def __call__(self, value):
        """Business rules of Email address"""
        if (
            # should contain one "@" symbol
            value.count("@") != 1
            or value.startswith(("@", "."))
            or value.endswith(("@", "."))
            or value in ["..", ".@", "@."]
            or len(value.split("@")[0]) > 64
            or any(len(label) > 63 for label in value.split("@")[1].split("."))
            or not all(
                label[0].isalnum()
                and label[-1].isalnum()
                and all(c.isalnum() or c == "-" for c in label)
                for label in value.split("@")[1].split(".")
            )
            or not all(c.isprintable() and not c.isspace() for c in value)
        ):
            raise ValidationError(self.error)


class Email(ValueObject):
    """An email address value object, with two identified parts:
    * local_part
    * domain_part
    """

    # This is the external facing data attribute
    address: str = field(max_length=254, validators=[EmailValidator()])


class User(Aggregate):
    email: Email | None = None
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)
```

Note

You can also put a Value Object's class name in quotes in the annotation. Protean resolves the name when the domain is initialized. This can help avoid the problem of circular references.

```
class User(Aggregate):
    email: "Email | None" = None
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)
```

You can supply an email address when you create a user object. The `Email` value object runs its own validations.

```
...
In [1]: user = User(
   ...:     email=Email(address='john.doe@gmail.com'),
   ...:     name='John Doe',
   ...:     timezone='America/Los_Angeles'
   ...: )

In [2]: user.to_dict()
Out[2]:
{'email': {'address': 'john.doe@gmail.com'},
 'name': 'John Doe',
 'timezone': 'America/Los_Angeles',
 'id': '9b03b7ff-ccfa-41f8-9467-b98588aa4302',
 '_version': -1}
```

Supplying an invalid email address throws a `ValidationError`:

```
In [3]: User(
   ...:     email=Email(address='john.doegmail.com'),
   ...:     name='John Doe',
   ...:     timezone='America/Los_Angeles'
   ...: )
ValidationError: {'address': ['Invalid email address']}
```

## Assign a value

Pass the value object when you create the aggregate or entity that holds it:

```
import decimal

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a decimal value
    """

    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4, min_value=0)


class Account(Aggregate):
    balance: Balance | None = None
    name: str | None = field(max_length=30, default=None)
```

`Balance` holds money, so `amount` is a `decimal.Decimal`. The shell sessions import the class as `D`: `from decimal import Decimal as D`.

```
...
In [1]: account = Account(
   ...:     balance=Balance(currency="USD", amount=D("100.00")),
   ...:     name="Checking"
   ...:     )

In [2]: account.to_dict()
Out[2]:
{'balance': {'currency': 'USD', 'amount': '100.00'},
 'name': 'Checking',
 'id': '74731f8b-a58e-4666-858b-b2e57e42ce68',
 '_version': -1}
```

A keyword such as `balance_currency="USD"` raises a `ValidationError` that says to pass `balance=Balance(...)` instead.

To change the balance, assign a new `Balance` object. A value object [refuses a change to its own fields](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/#value-objects-are-immutable).

## Nest value objects

Name one value object class in the annotation of a field of another:

```
class GeoLocation(ValueObject):
    latitude: float
    longitude: float


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)
    location: GeoLocation | None = None
```

A value object can also name a nested value object by a string, such as `location: "GeoLocation | None" = None`. The nested class can then come later in the module or live in another module. When the defining function or module already holds the name, Pydantic resolves it as Python defines the class. Otherwise Pydantic resolves it at `domain.init()`. It searches the defining function first, then the registered value objects, then the defining module. A name that two registered value objects share is left out of that search. `domain.init()` raises `ConfigurationError` when no place holds a name in the annotation.

The domain resolves these names in its registered value objects. It also resolves them in the value objects that a registered element embeds by class, as `address: Address | None` or `addresses: list[Address]`.

Build a nested value object and pass it in:

```
class Store(Aggregate):
    name: str | None = field(max_length=100, default=None)
    address: Address


domain.init()

with domain.domain_context():
    store = Store(
        name="Downtown",
        address=Address(
            street="123 Main St",
            city="Springfield",
            zip_code="62701",
            location=GeoLocation(latitude=39.78, longitude=-89.65),
        ),
    )
    assert store.address.location == GeoLocation(latitude=39.78, longitude=-89.65)
```

The aggregate takes a value object, and has no attribute for a column name. A keyword or an assignment such as `address_city="Springfield"` raises a `ValidationError` that says to pass `address=Address(...)` instead. A repository filter names the attribute by its path, as in `filter(address__city="Springfield")`.

[Values, columns and options](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form) lists the database columns that an embedded value object gets.

## Build a value object from a dictionary

`from_dict` builds an object from a dictionary, such as the body of an API request. It builds each nested dictionary as the value object its field declares:

```
from decimal import Decimal as D

with domain.domain_context():
    account = Account.from_dict(
        {
            "balance": {"currency": "USD", "amount": D("100.00")},
            "name": "Checking",
        }
    )
    assert account.balance == Balance(currency="USD", amount=D("100.00"))
```

The constructor refuses a dictionary where it expects a value object:

```
# fragment
Account(balance={"currency": "USD", "amount": D("100.00")}, name="Checking")
# ValidationError: {'balance': ['Expected a Balance object and got a dict. Build it with Balance.from_dict(...).']}
```

An assignment raises the same error. See [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) for the keys it takes and the errors it raises.

## Enforce a rule across fields

Write an `@invariant.post` method for a rule that needs more than one field. Protean runs it each time a value object is created, and when a repository loads one:

```
import decimal

from protean import Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)

    @invariant.post
    def check_balance_is_positive_if_currency_is_USD(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})
```

```
In [1]: Balance(currency="USD", amount=D("-100.00"))
...
ValidationError: {'balance': ['Balance cannot be negative for USD']}
```

### Choose a validator or an invariant

- When the rule needs one field, such as "is this a valid phone number?", attach a validator to the field, as in `validators=[EmailValidator()]`.
- When the rule needs two or more fields, such as "balance cannot be negative for USD", write an `@invariant.post` method.

[When Protean checks an invariant](https://docs.proteanhq.com/dev/concepts/foundations/invariants/#when-protean-checks-an-invariant) lists the moments an invariant runs. [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md) assigns each kind of check to a layer.

## Compute a default from other fields

Compute a default that depends on other attributes in a factory classmethod, by the rule in [Compute a default from other fields](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#defaults-from-other-fields) in the aggregates guide:

```
from datetime import datetime


class Duration(ValueObject):
    start: datetime
    end: datetime
    total_seconds: float | None = None

    @classmethod
    def between(
        cls, start: datetime, end: datetime, total_seconds: float | None = None
    ) -> "Duration":
        if total_seconds is None:
            total_seconds = (end - start).total_seconds()
        return cls(start=start, end=end, total_seconds=total_seconds)
```

`Duration.between` sets `total_seconds` to `3600.0` for a start and end one hour apart.

## Replace fields

Call `replace()` to create a new instance with some fields changed, as `dataclasses.replace()` does:

```
from decimal import Decimal as D

balance = Balance(currency="USD", amount=D("100.00"))
updated = balance.replace(amount=D("200.00"))

assert updated.amount == D("200.00")
assert updated.currency == "USD"  # unchanged fields are preserved
assert balance.amount == D("100.00")  # original is not modified
```

`replace()` copies the current field values, except those of `@computed` fields, overlays the provided keyword arguments, and constructs a new instance of the same class. The new instance computes its own `@computed` values. Invariants are re-validated on the new instance, so invalid replacements are rejected. Here `Balance` is the version from [Enforce a rule across fields](#invariants), which rejects negative USD amounts:

```
# fragment
import decimal

from protean import Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)

    @invariant.post
    def check_balance_is_positive_if_currency_is_USD(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})



balance = Balance(currency="USD", amount=D("100.00"))

try:
    balance.replace(amount=D("-100.00"))
except ValidationError as exc:
    print(exc.messages)  # {'balance': ['Balance cannot be negative for USD']}
```

Passing `field=None` explicitly sets the field to `None`. It does not keep the old value. Only omitted fields retain their original values:

```
class Profile(ValueObject):
    name: str = field(max_length=50)
    nickname: str | None = field(max_length=50, default=None)


profile = Profile(name="Alice", nickname="Ali")
cleared = profile.replace(nickname=None)

assert cleared.nickname is None  # explicitly set to None
```

Unknown field names raise `IncorrectUsageError`:

```
from protean.exceptions import IncorrectUsageError

try:
    balance.replace(nonexistent=42)
except IncorrectUsageError as exc:
    print(exc)  # Unknown field(s) for Balance: nonexistent
```

`replace()` also works with nested value objects. Pass a new value object instance for the nested field, or omit it to preserve the original.

## Carry entity data in a value object

A command or an event holds a value object in place of an entity, such as the `OrderItem` data in a `PlaceOrder` command.

Write the value object class, and declare each field that the message carries. Give each field the entity's type and limits, such as `max_length`, `precision` and `scale`, so that the command refuses a value that the entity would refuse:

```
class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)


# A VO mirroring OrderItem's fields
class OrderItemVO(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)
```

Three kinds of entity field need a decision:

- **Identity fields are optional**: Declare `id: str | None = None`, so that the caller can leave out the identity of a new item. A value object refuses `identifier=True` and `unique=True`.
- **The link to the parent stays out**: Protean adds `order` and `order_id` to `OrderItem`, and sets them when the item joins an order.
- **Child entities become value objects**: Write a value object for each child entity, and annotate the field with it, such as `list[OrderItemVO]`.

A payload can carry fewer fields than the entity. `OrderItemPayload` leaves out `internal_notes`:

```
class OrderItemPayload(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
```

### Put the payload in a command

Annotate the field of the command or event with the value object class:

```
class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemVO] = field(default_factory=list)
```

### Convert the payload back to an entity

Call the `from_value_object()` classmethod on the entity, for example in a command handler:

```
class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(customer_id=command.customer_id, items=items)
        return order
```

`from_value_object()` drops each `None` in an identifier, unique or `timestamp()` field of the value object and of its nested children. Protean then generates each identifier declared with `auto()` or a `default_factory`, and the added `id`. It also fills the times and constructs the entity. An identifier with no default, such as `sku: str = field(identifier=True, max_length=20)`, raises `ValidationError` when the value object holds `None` for it. An entity of an event-sourced aggregate, and each child in it, takes no time from the value object. An event sets those times.

### Find fields missing from a payload

`protean check` compares a payload with the entity it converts to. This `OrderItemPayload` leaves out a field of `OrderItem`:

```
# fragment
class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"]


class OrderItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1)
    gift_note: str | None = None


class OrderItemPayload(ValueObject):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemPayload]
```

The handler converts each payload with the same `from_value_object()` call:

```
# fragment
class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> Order:
        items = [OrderItem.from_value_object(item) for item in command.items]
        return Order(customer_id=command.customer_id, items=items)
```

`OrderItem` has a `gift_note` field that `OrderItemPayload` does not declare. The handler runs, and every item has `gift_note` set to `None`. `protean check` reports the missing field:

```
Value object `OrderItemPayload` does not declare field `gift_note` of `OrderItem`. `ordering.PlaceOrderHandler.place, line 44` converts `OrderItemPayload` to `OrderItem`.
```

Add `gift_note: str | None = None` to `OrderItemPayload` to clear the finding. [`VALUE_OBJECT_ENTITY_MISMATCH`](https://docs.proteanhq.com/dev/reference/check-rules/value-object-entity-mismatch/index.md) lists the options the rule compares and the calls it reads.

### Get value objects in fact events

A [fact event](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events) carries the child entities of its aggregate as value objects. Protean generates these value objects when the aggregate sets `fact_events=True`, so you write none.

## Common errors

The [errors table](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#value-object-errors) lists the common exceptions from declaring, creating or changing a value object. [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation) lists the errors that an invalid declaration raises.

______________________________________________________________________

See also

**Concept overview:** [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md): Immutable objects defined by their attributes, not identity.

**Decision guidance:** [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): When to use a value object vs. an entity.

**Patterns:**

- [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md): When and why to wrap raw types in domain-specific value objects.
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Where value object validation fits in the overall validation strategy.
- [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): How fact events use entity-to-VO projection for cross-context state transfer.
