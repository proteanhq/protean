# Equality and Immutability

A value object is compared by its attribute values and cannot be changed once created. It has no identity field.

## Equality

### Value-Based Equality

Value objects are equal when all their attributes match. A Decimal amount matches by its
numeric value (see [Decimal Amounts Compare by Value](#decimal-amounts-compare-by-value)):

```python
from decimal import Decimal

from protean import ValueObject
from protean.exceptions import IncorrectUsageError


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)


# Two instances with same values
m1 = Money(currency="USD", amount=Decimal("100.00"))
m2 = Money(currency="USD", amount=Decimal("100.00"))

# They are equal
assert m1 == m2

# Different values are not equal
m3 = Money(currency="EUR", amount=Decimal("100.00"))
assert m1 != m3
```

This is fundamentally different from entities, where identity matters:

```python
class Order(Aggregate):
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order):
    product_id: str = field(max_length=36)
    quantity: int
```

The [example at the end of this page](#a-runnable-example) initializes the domain and shows that two `LineItem` entities with the same attributes but different identities are not equal.

### Every Stored Attribute Matters

Every stored attribute must match for two value objects to be equal. Equality leaves out `@computed` values:

```python
class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str = field(max_length=100)
    postal_code: str = field(max_length=20)


addr1 = Address(
    street="123 Main St",
    city="Boston",
    state="MA",
    postal_code="02101"
)

addr3 = Address(
    street="123 Main St",  # Same street
    city="Boston",
    state="MA",
    postal_code="02102"    # Different postal code
)

# One attribute differs
assert addr1 != addr3
```

### Decimal Amounts Compare by Value

A value object compares its field values as Python holds them. `decimal.Decimal` treats
the amounts `1.0` and `1.00` as equal, with equal hashes, so two value objects that differ
only in the scale of an amount are equal and collapse to one entry in a set:

```python
from decimal import Decimal

assert Money(currency="USD", amount=Decimal("1.0")) == Money(currency="USD", amount=Decimal("1.00"))
assert len({Money(currency="USD", amount=Decimal("1.0")), Money(currency="USD", amount=Decimal("1.00"))}) == 1
```

The value keeps its scale. `to_dict()` still renders an amount of `1.00` as `"1.00"`, so quantize
amounts in the methods that build them, as `with-methods.md` does, when the stored or
serialized form matters.

### Nested Value Objects

Equality cascades through nested value objects:

```python
class Coordinates(ValueObject):
    latitude: float
    longitude: float


class Location(ValueObject):
    name: str = field(max_length=100)
    coordinates: Coordinates | None = None


loc1 = Location(
    name="Office",
    coordinates=Coordinates(latitude=40.7, longitude=-74.0)
)

loc2 = Location(
    name="Office",
    coordinates=Coordinates(latitude=40.7, longitude=-74.0)
)

# Deep equality - nested VOs also compared
assert loc1 == loc2
```

## Immutability

Assigning to any field of a value object raises `IncorrectUsageError`. To change a value, build a new instance. A method that "changes" a value returns a new instance and leaves the original as it was; see [Value Objects with Methods](./with-methods.md).

### Why Immutability Matters

A value object is hashable, and it cannot change, so it can serve as a cache or dictionary key:

```python
# Value objects can be cached safely
cache = {}

address = Address(street="123 Main St", city="Boston", state="MA", postal_code="02101")
cache[address] = "Delivery zone 3"  # the result of an expensive lookup

# Address can't change, so cache entry remains valid.
# An equal address finds the same entry.
assert cache[Address(street="123 Main St", city="Boston", state="MA", postal_code="02101")] == "Delivery zone 3"
```

### Immutability in Aggregates

When value objects are embedded in aggregates, replace them entirely:

```python
class Account(Aggregate):
    balance: Money | None = None
```

The [example at the end of this page](#a-runnable-example) replaces an `Account`'s `balance` with a new `Money` instance.

## No Identity

### Value Objects Have No ID

Marking a field as the identifier raises `IncorrectUsageError` when the class statement runs:

```python
import pytest

with pytest.raises(IncorrectUsageError):

    class Address(ValueObject):
        id: str = auto(identifier=True)  # Value objects cannot have identity fields
        street: str | None = field(max_length=200, default=None)
```

A field with `auto()` and no `identifier=True` raises `IncorrectUsageError` too: ``Value Objects have no identity, so they cannot contain `auto()` (field 'id'). Use `field(default_factory=...)`.``

### Value Objects Cannot Be Unique

Marking a field `unique=True` raises `IncorrectUsageError` when the class statement runs, in the same way: "Value Objects cannot contain fields marked 'unique'".

## Practical Implications

### In Collections

Value objects can be used in sets because equality is well-defined:

```python
addresses = set()
addresses.add(Address(street="123 Main St", city="Boston", state="MA", postal_code="02101"))
addresses.add(Address(street="123 Main St", city="Boston", state="MA", postal_code="02101"))  # Same values

# Set contains only one address (they're equal)
assert len(addresses) == 1
```

### In Comparisons

```python
class Order(Aggregate):
    shipping_address: Address | None = None
    billing_address: Address | None = None

    def uses_same_address_for_billing(self) -> bool:
        # Equality comparison
        return self.shipping_address == self.billing_address
```

## Testing Equality and Immutability

```python
from decimal import Decimal

import pytest


def test_value_object_equality():
    m1 = Money(currency="USD", amount=Decimal("100.00"))
    m2 = Money(currency="USD", amount=Decimal("100.00"))
    m3 = Money(currency="EUR", amount=Decimal("100.00"))

    # Same values are equal
    assert m1 == m2
    # Different values are not equal
    assert m1 != m3

def test_value_object_immutability():
    money = Money(currency="USD", amount=Decimal("100.00"))

    with pytest.raises(IncorrectUsageError):
        money.currency = "EUR"

    with pytest.raises(IncorrectUsageError):
        money.amount = Decimal("200.00")

def test_nested_value_object_equality():
    loc1 = Location(
        name="Office",
        coordinates=Coordinates(latitude=40.7, longitude=-74.0)
    )
    loc2 = Location(
        name="Office",
        coordinates=Coordinates(latitude=40.7, longitude=-74.0)
    )

    assert loc1 == loc2
```

## Common Mistakes

**Expecting identity-based equality** ❌
```python
from decimal import Decimal

m1 = Money(currency="USD", amount=Decimal("100.00"))
m2 = Money(currency="USD", amount=Decimal("100.00"))

# Wrong assumption: they're different objects
if m1 is not m2:  # True, but misleading
    # They're EQUAL even though not same object
    assert m1 == m2  # True!
```

## A runnable example

Initialize the domain. Then run the `LineItem` identity check and the `Account` balance replacement together:

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    # Two entities with same attributes but different IDs
    item1 = LineItem(product_id="PROD-1", quantity=5)
    item2 = LineItem(product_id="PROD-1", quantity=5)

    # They are NOT equal (different identities)
    assert item1 != item2

    account = Account(balance=Money(currency="USD", amount=Decimal("1000.00")))

    # Cannot modify VO attribute
    # account.balance.amount = Decimal("1500.00")  # Raises IncorrectUsageError

    # Replace entire VO
    account.balance = Money(currency="USD", amount=Decimal("1500.00"))
```

## Related

- [Value Objects with Methods](./with-methods.md): Methods that return new instances
- [Value Objects in Aggregates](./in-aggregates.md): Replacing VOs in aggregates
- [Anti-patterns](./anti-patterns.md): Common equality/immutability mistakes
