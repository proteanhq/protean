# Equality and Immutability

A value object is compared by its attribute values and cannot be changed once created. It has no identity field.

## Equality

### Value-Based Equality

Value objects are equal when all their attributes match. A Decimal amount matches by its
numeric value (see [Decimal Amounts Compare by Value](#decimal-amounts-compare-by-value)):

```python
from decimal import Decimal as D

from protean import ValueObject

from protean.exceptions import IncorrectUsageError


class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)


# Two instances with same values
m1 = Money(currency="USD", amount=D("100.00"))
m2 = Money(currency="USD", amount=D("100.00"))

# They are equal
assert m1 == m2

# Different values are not equal
m3 = Money(currency="EUR", amount=D("100.00"))
assert m1 != m3
```

This is fundamentally different from entities, where identity matters:

```python
class Order(Aggregate):
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    product_id: String(required=True)
    quantity: Integer(required=True)
```

The [example at the end of this page](#a-runnable-example) initializes the domain and shows that two `LineItem` entities with the same attributes but different identities are not equal.

### All Attributes Matter

Every attribute must match for two value objects to be equal:

```python
class Address(ValueObject):
    street: String(required=True)
    city: String(required=True)
    state: String(required=True)
    postal_code: String(required=True)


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
`D("1.0")` and `D("1.00")` as equal, with equal hashes, so two value objects that differ
only in the scale of an amount are equal and collapse to one entry in a set:

```python
assert Money(currency="USD", amount=D("1.0")) == Money(currency="USD", amount=D("1.00"))
assert len({Money(currency="USD", amount=D("1.0")), Money(currency="USD", amount=D("1.00"))}) == 1
```

The value keeps its scale. `to_dict()` still renders `D("1.00")` as `"1.00"`, so quantize
amounts in the methods that build them, as `with-methods.md` does, when the stored or
serialized form matters.

### Nested Value Objects

Equality cascades through nested value objects:

```python
class Coordinates(ValueObject):
    latitude: Float(required=True)
    longitude: Float(required=True)


class Location(ValueObject):
    name: String(required=True)
    coordinates = ValueObjectField(Coordinates)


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
    balance = ValueObjectField(Money)
```

The [example at the end of this page](#a-runnable-example) replaces an `Account`'s `balance` with a new `Money` instance. It also shows the flattened form Protean accepts at creation.

## No Identity

### Value Objects Have No ID

Marking a field as the identifier raises `IncorrectUsageError` when the class statement runs:

```python
import pytest

with pytest.raises(IncorrectUsageError):

    class Address(ValueObject):
        id: Auto(identifier=True)  # Value objects cannot have identity fields
        street: String()
```

A plain `Auto()` field without `identifier=True` is accepted. It is not an identity: it generates a new value for every instance, and that value takes part in equality, so two addresses with the same street compare unequal. Leave such fields out of value objects.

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
    shipping_address = ValueObjectField(Address)
    billing_address = ValueObjectField(Address)

    def uses_same_address_for_billing(self) -> bool:
        # Equality comparison
        return self.shipping_address == self.billing_address
```

## Testing Equality and Immutability

```python
import pytest


def test_value_object_equality():
    m1 = Money(currency="USD", amount=D("100.00"))
    m2 = Money(currency="USD", amount=D("100.00"))
    m3 = Money(currency="EUR", amount=D("100.00"))

    # Same values are equal
    assert m1 == m2
    # Different values are not equal
    assert m1 != m3

def test_value_object_immutability():
    money = Money(currency="USD", amount=D("100.00"))

    with pytest.raises(IncorrectUsageError):
        money.currency = "EUR"

    with pytest.raises(IncorrectUsageError):
        money.amount = D("200.00")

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
m1 = Money(currency="USD", amount=D("100.00"))
m2 = Money(currency="USD", amount=D("100.00"))

# Wrong assumption: they're different objects
if m1 is not m2:  # True, but misleading
    # They're EQUAL even though not same object
    assert m1 == m2  # True!
```

## A runnable example

Initialize the domain. Then run the `LineItem` identity check and the `Account` balance replacement together:

```python
domain.init()

with domain.domain_context():
    # Two entities with same attributes but different IDs
    item1 = LineItem(product_id="PROD-1", quantity=5)
    item2 = LineItem(product_id="PROD-1", quantity=5)

    # They are NOT equal (different identities)
    assert item1 != item2

    account = Account(balance=Money(currency="USD", amount=D("1000.00")))

    # Cannot modify VO attribute
    # account.balance.amount = D("1500.00")  # Raises IncorrectUsageError

    # Replace entire VO
    account.balance = Money(currency="USD", amount=D("1500.00"))

    # Or pass the VO's fields flattened, one level deep (only at creation)
    account = Account(balance_currency="USD", balance_amount=D("1000.00"))
```

## Related

- [Value Objects with Methods](./with-methods.md): Methods that return new instances
- [Value Objects in Aggregates](./in-aggregates.md): Replacing VOs in aggregates
- [Anti-patterns](./anti-patterns.md): Common equality/immutability mistakes
