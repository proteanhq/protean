# Value Objects

DDD CQRS ES

Value Objects represent distinct domain concepts, with attributes, behavior and validations built into them. They don't have distinct identities, so they are *identified* by attributes values. They tend to act primarily as data containers, enclosing attributes of primitive types.

## Defining a Value Object

Consider the example of an Email Address. You can treat a user's email as a plain string. The checks for a correct value (an email address) then go either in the lifecycle methods of the `User` class or in separate business logic in the services layer.

But an Email is more than just another string in the system. It has well-defined, explicit rules associated with it, like:

- The presence of an @ symbol
- A string with acceptable - characters (like . or \_) before the @ symbol
- A valid domain URL right after the @ symbol
- The domain URL to be among the list of acceptable domains, if defined
- A total length of less 255 characters

So it makes better sense to make Email a Value Object. It has a simple string representation to the outer world, but it keeps a distinct local_part (the part of the email address before @) and domain_part (the domain part of the address). Any value assignment must satisfy the domain rules listed above.

Below is a sample implementation of the `Email` concept as a Value Object:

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

The complex validation logic of an email address is contained in a validator class attached to the `Email` Value Object. Assigning an invalid email address now raises a `ValidationError`.

```
In [1]: Email(address="john.doe@gmail.com")
Out[1]: <Email: Email object ({'address': 'john.doe@gmail.com'})>

In [2]: Email(address="john.doegmail.com")
...
ValidationError: {'address': ['Invalid email address']}
```

`Email` is now a Value Object that can be used across your application.

Note

This example was for illustration purposes only. It is better to validate an email address with [regex](https://emailregex.com/).

## Configuration

The [`ValueObject`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#value-object) reference lists each option the class statement accepts.

## Embedding Value Objects

Value Objects can be embedded into Aggregates and Entities by naming the class in a field's annotation:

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

## Assigning Values

Value Objects are typically initialized along with the enclosing entity.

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

You assign a value by passing a `Balance` object:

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

A keyword such as `balance_currency="USD"` raises a `ValidationError` that says to pass `balance=Balance(...)` instead. You change the balance by assigning a new `Balance` object, because Value Objects are immutable. Read more in the [Immutability](#immutability) section.

Replacing the whole Value Object, rather than editing its attributes, also keeps every invariant satisfied at all times.

## Nested Value Objects

Value objects can be composed of other value objects, forming richer domain concepts:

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

A value object can also name a nested value object by a string, such as `location = ValueObject("GeoLocation")`. At `domain.init()`, the domain looks the name up among its registered value objects, by class name or by fully qualified name. The nested class can then come later in the module or live in another module. Sometimes the registry holds no value object with that name, or holds two. The field then takes the class that Pydantic finds in the defining function or module, and that class must be a value object. `domain.init()` raises `ConfigurationError` when the name leads to no value object.

A string annotation such as `location: "GeoLocation | None" = None` follows Pydantic's lookup. When the defining function or module already holds the name, Pydantic resolves it as Python defines the class. Otherwise Pydantic resolves it at `domain.init()`. It searches the defining function first, then the registered value objects, then the defining module. A name that two registered value objects share is left out of that search. `domain.init()` raises `ConfigurationError` when no place holds a name in the annotation.

The domain resolves these names in its registered value objects. It also resolves them in the value objects that a registered element embeds by class, as `ValueObject(Address)`, `List(content_type=ValueObject(Address))` or `addresses: list[Address]`.

When a value object is embedded in an aggregate, the database stores its fields flattened one level. Each column name joins the aggregate's field name and the value object's field name with an underscore. A value object field that sets `referenced_as` uses that name as its column name. A nested value object is stored whole in one column.

| Aggregate field | VO field   | Database column                              |
| --------------- | ---------- | -------------------------------------------- |
| `address`       | `street`   | `address_street`                             |
| `address`       | `city`     | `address_city`                               |
| `address`       | `zip_code` | `address_zip_code`                           |
| `address`       | `location` | `address_location` (the whole `GeoLocation`) |

Build a nested value object and pass it in:

```
class Store(Aggregate):
    name: str | None = field(max_length=100, default=None)
    address: Address | None = None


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
    assert store.address.location.latitude == 39.78
```

The aggregate takes a value object, and has no attribute for a column name. A keyword or an assignment such as `address_city="Springfield"` raises a `ValidationError` that says to pass `address=Address(...)` instead. A repository filter names the attribute by its path, as in `filter(address__city="Springfield")`.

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

## Invariants

When a validation spans across multiple fields, you can specify it in an `invariant` method. These methods are executed every time the value object is initialized.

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

### Field Validators vs. Invariants

Protean offers two ways to validate value object data:

- **Field-level `validators`**: Callable validators attached to individual fields (e.g. `validators=[EmailValidator()]`). Use these for single-field format validation, "is this a valid email?" or "is this a valid phone number?"
- **`@invariant.post` methods**: Cross-field business rules that span multiple attributes (e.g. "balance cannot be negative for USD"). Use these when validation depends on the combination of two or more fields.

As a rule of thumb: if the rule involves only one field, use a field validator; if it involves multiple fields, use an invariant.

Refer to the [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md) guide for a deeper explanation, and [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md) for the overall strategy.

## Defaults from other fields

Compute a default that depends on other attributes in a factory classmethod, by the rule in [Defaults from other fields](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#defaults-from-other-fields) in the aggregates guide:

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

## Equality

Two value objects are considered to be equal if their values are equal.

```
import decimal

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: decimal.Decimal = field(precision=19, scale=4)
```

```
In [1]: bal1 = Balance(currency='USD', amount=D('100.00'))

In [2]: bal2 = Balance(currency='USD', amount=D('100.00'))

In [3]: bal3 = Balance(currency='CAD', amount=D('100.00'))

In [4]: bal1 == bal2
Out[4]: True

In [5]: bal1 == bal3
Out[5]: False
```

Value objects compare and hash the values of their fields, except [`@computed`](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#storing-a-computed-value) fields. `D('100.0')` and `D('100.00')` therefore count as the same amount. A `Balance` holding one equals a `Balance` holding the other, and both hash the same. `to_dict()` still keeps each amount as it was given, so the two render as `"100.0"` and `"100.00"`. A value object never equals a value object of a different class, including a subclass, even when the field values match.

## Identity

Unlike Aggregates and Entities, Value Objects do not have any inbuilt concept of unique identities. This allows two instances of value objects to be swapped or even be replaced by a single object instance.

Because Value Objects have no unique identity, no functionality related to identity or uniqueness applies to them.

For example, when you mark a Value Object field with `unique = True` or `identifier = True`, Protean raises an `IncorrectUsageError` exception.

```
In [1]: class Balance(ValueObject):
   ...:     currency: str = field(max_length=3, unique=True)
   ...:     amount: decimal.Decimal = field(precision=19, scale=4)
...
IncorrectUsageError: "Value Objects cannot contain fields marked 'unique' (field 'currency')"
```

A Value Object also has no `id_field`. Asking for it returns `None`:

```
In [4]: from protean.utils.reflection import id_field

In [5]: id_field(Balance) is None
Out[5]: True
```

## Immutability

A Value Object cannot be altered once initialized. Trying to do so raises an `IncorrectUsageError`.

```
In [1]: bal1 = Balance(currency='USD', amount=D('100.00'))

In [2]: bal1.currency = "CAD"
...
IncorrectUsageError: "Value Objects are immutable and cannot be modified once created"
```

A list, dict or set field value refuses in-place changes too. A call such as `append()` or an item assignment raises the same `IncorrectUsageError`. Build the new value and pass it to `replace()`. [Container fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) states which nested values refuse changes.

## Replacing Fields

Since value objects are immutable, you cannot modify them after creation. Instead, use `replace()` to create a new instance with selected fields changed, similar to `dataclasses.replace()`:

```
from decimal import Decimal as D

balance = Balance(currency="USD", amount=D("100.00"))
updated = balance.replace(amount=D("200.00"))

assert updated.amount == D("200.00")
assert updated.currency == "USD"  # unchanged fields are preserved
assert balance.amount == D("100.00")  # original is not modified
```

`replace()` copies the current field values, except those of `@computed` fields, overlays the provided keyword arguments, and constructs a new instance of the same class. The new instance computes its own `@computed` values. Invariants are re-validated on the new instance, so invalid replacements are rejected. Here `Balance` is the version from [Invariants](#invariants), which rejects negative USD amounts:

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
updated = profile.replace(nickname=None)

assert updated.nickname is None  # explicitly set to None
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

## Hashability

Because value objects are immutable and define equality by their attributes, they are hashable by default. This means you can use them as dictionary keys or in sets:

```
# fragment
prices = {
    Balance(currency="USD", amount=D("9.99")): "budget",
    Balance(currency="USD", amount=D("99.99")): "premium",
}

unique_emails = {Email(address="a@b.com"), Email(address="c@d.com")}
```

`hash()` hashes the value of a field whose type hashes by value, such as an `Integer`, a `Date`, a `String` without `choices` or a nested value object. When one of these fields holds an unhashable value, `hash()` raises a `TypeError` that names the value object and the field. An instance of a `date` subclass that sets `__hash__ = None` is one such value. The cause of the error is the original `TypeError`. For a nested value object, the cause is the error of the inner value object, and the original `TypeError` is the cause of that error. A field of another type, such as a `List`, a `Dict` or a `String` with `choices`, adds a constant to the hash and raises nothing, even when it holds an unhashable value.

## Projecting Entities into Value Objects

When building commands and events, you often need a value object that mirrors an entity's fields, for example, to carry `OrderItem` data in a `PlaceOrder` command. Manually duplicating the fields is tedious and error-prone. Protean provides `value_object_from_entity()` to auto-generate the VO class. The example writes `OrderItemVO` by hand. The class has the fields that `value_object_from_entity(OrderItem)` copies, and it also declares the `max_length`, `precision` and `scale` limits of `OrderItem`:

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

The call returns a class named `OrderItemValueObject`. The generated class has the same fields as `OrderItem`, with these adjustments:

- **Identity fields become optional**: Identifier and unique fields are made optional with `None` defaults, since identity is not a value concern.
- **`Reference` fields are excluded**: Foreign key references are infrastructure concerns, not domain values.
- **`HasOne`/`HasMany` associations are recursively converted**: Child entities become nested value objects or lists of value objects. The target must be a class at projection time. A target still named by a string raises `IncorrectUsageError` (see [Common errors](#common-errors)).
- **Private fields (prefixed with `_`) are skipped.**
- **Most limits are not copied**: each field keeps its type, `choices`, required flag, default and `min_length`. The copy drops the field's own `max_length`, `min_value`, `max_value`, `precision` and `scale`, with two exceptions. A [`Custom` field](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md) still checks each of these limits, and a field with a `converter` still checks `min_value` and `max_value`. A collection still checks the limits that a [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) sets on its items.

The `name` argument sets the generated class name, and `exclude` takes the names of the fields to leave out. The example writes `OrderItemPayload` by hand. The class leaves out `internal_notes` and declares the limits of the other fields:

```
class OrderItemPayload(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
```

### Inline field descriptor

For inline use in commands and events, use the `ValueObjectFromEntity` field descriptor instead of calling `value_object_from_entity()` separately. The annotated form of such a field names a written class:

```
class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemVO] = field(default_factory=list)
```

`ValueObjectFromEntity(OrderItem)` derives the VO class from the entity at class-body evaluation time, with no separate variable.

### Round-trip: VO back to Entity

To convert a value object back into an entity instance (e.g., in a command handler), use the `from_value_object()` classmethod on the entity:

```
class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(customer_id=command.customer_id, items=items)
        return order
```

`from_value_object()` drops each `None` in an identifier, unique or `timestamp()` field of the value object and of its nested children. Protean then generates each identifier that has a default, such as the added `id`, fills the times and constructs the entity. An identifier with no default, such as `String(identifier=True)`, raises `ValidationError` when the value object holds `None` for it. An entity of an event-sourced aggregate, and each child in it, takes no time from the value object. An event sets those times. This is the inverse of `value_object_from_entity()`.

### Payload written by hand

You can also write the payload class yourself. Declare each entity field that the command carries, with the entity's type and limits:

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

Add `gift_note: str | None = None` to `OrderItemPayload` to clear the finding. [`VALUE_OBJECT_ENTITY_MISMATCH`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/value-object-entity-mismatch/index.md) lists the options the rule compares and the calls it reads.

### Fact event refactoring

Protean's fact event generation internally uses `value_object_from_entity()` to convert entity associations in aggregates. If your aggregate has `fact_events=True` and contains `HasOne`/`HasMany` entity associations, the generated fact event automatically includes value object projections of those entities.

## Common Errors

| Exception             | When it occurs                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | Field validation fails during construction (e.g. missing `required` field, invalid format). Contains a `messages` dict.                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `ValidationError`     | An `@invariant.post` check raises a validation error (e.g. "balance cannot be negative for USD").                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `IncorrectUsageError` | Trying to modify a value object attribute after creation (value objects are immutable). Use `replace()` instead.                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `IncorrectUsageError` | Passing an unknown field name to `replace()`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `IncorrectUsageError` | Defining a field with `unique=True` or `identifier=True`, value objects have no concept of identity.                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `IncorrectUsageError` | A field names an entity or an aggregate, or is a `HasOne`, `HasMany` or `Reference` field. Declare a value object with the fields it needs, and use it as the type. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`.                                                                                                                                                                                                                                                                                       |
| `IncorrectUsageError` | Projecting an entity with `value_object_from_entity()` or `ValueObjectFromEntity` while a `HasOne`, `HasMany` or `ValueObject` field it projects still names its target as a string. Pass the target class itself. A `value_object_from_entity()` call can also run after `domain.init()`, which resolves the string. A `ValueObjectFromEntity` field in a module-level class body runs before `domain.init()`, so it needs the class. A top-level field named in the `exclude` argument of `value_object_from_entity()` is skipped and never raises. |

______________________________________________________________________

See also

**Concept overview:** [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md): Immutable objects defined by their attributes, not identity.

**Decision guidance:** [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): When to use a value object vs. an entity.

**Patterns:**

- [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md): When and why to wrap raw types in domain-specific value objects.
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Where value object validation fits in the overall validation strategy.
- [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): How fact events use entity-to-VO projection for cross-context state transfer.
