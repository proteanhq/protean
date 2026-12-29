# Aggregates with Value Objects

Aggregates use value objects to represent complex, immutable data types that don't have identity. Two value objects with the same attributes are equal.

## Code

The complete implementation is in [assets/aggregate_with_value_object/domain.py](../assets/aggregate_with_value_object/domain.py).

## Walkthrough

### Defining Value Objects

```python
from decimal import Decimal


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(
            amount=self.amount + other.amount,
            currency=self.currency
        )

    def multiply(self, factor: int) -> "Money":
        return Money(amount=self.amount * factor, currency=self.currency)


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    postal_code: str | None = field(max_length=20, default=None)
    country: str | None = field(max_length=100, default=None)

    def full_address(self) -> str:
        return f"{self.street}, {self.city} {self.postal_code}, {self.country}"
```

### Using Value Objects in Aggregates

```python
from protean.fields import field


class Order(Aggregate):
    customer_id: str
    lines: list["OrderLine"] = field(default_factory=list)

    # Value object fields
    shipping_address: Address | None = None
    billing_address: Address | None = None
```

The annotation names the value object class. `Address | None = None` makes the field optional.

### Using Value Objects in Entities

```python
class OrderLine(Entity, part_of="Order"):
    product_name: str = field(max_length=100)
    quantity: int
    unit_price: Money

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)
```

Creating instances needs an initialized domain and an active domain context.

## Flattening Value Object Attributes

When persisted, value object attributes are flattened into the parent:

```python
# For `shipping_address: Address` on Order,
# the database/storage holds:
# - shipping_address_street
# - shipping_address_city
# - shipping_address_postal_code
# - shipping_address_country
```

A repository filter names an attribute by its path, such as `shipping_address__city`. Your code reads the value through the object: `order.shipping_address.city`.

### Working with Value Objects

**Creating value objects:** Build each value object with its own fields.

**Using value objects in aggregates:** Pass the value object as the field's value. The same value object can fill more than one field, since it has no identity.

**Accessing value object attributes:** Read an attribute directly, or call a method the value object defines.

**Value object immutability:** A method that changes a value object, such as `multiply`, returns a new value object. The original is unchanged.

```python
domain.init()

with domain.domain_context():
    price = Money(amount="29.99", currency="USD")
    address = Address(
        street="123 Main St",
        city="San Francisco",
        postal_code="94102",
        country="USA"
    )

    order = Order(
        customer_id="C123",
        shipping_address=address,
        billing_address=address  # Can reuse - no identity issues
    )

    # Direct access
    order.shipping_address.city  # "San Francisco"

    # Through behavior
    full_addr = order.shipping_address.full_address()

    # This creates a NEW Money object
    new_price = price.multiply(2)
    print(price.amount)      # Still 29.99
    print(new_price.amount)  # 59.98
```

## Common Patterns

### Calculated Properties Using Value Objects

Add a property to the `Order` aggregate that folds its lines into one `Money`:

```python
# fragment
@property
def order_total(self) -> Money:
    total = Money(amount=0, currency="USD")
    for line in self.lines:
        total = total.add(line.line_total)
    return total
```

### Value Objects in Collections

```python
domain = Domain(name="Collections")

class Phone(ValueObject):
    country_code: str = field(max_length=5, default="+1")
    number: str = field(max_length=15)

class Contact(Aggregate):
    name: str = field(max_length=100)
    primary_phone: Phone | None = None
    # Use an entity instead when each phone needs an identity
    other_phones: list[Phone] = field(default_factory=list)
```

### Nested Value Objects

Value objects can contain other value objects:

```python
domain = Domain(name="Nested")

class Coordinates(ValueObject):
    latitude: float
    longitude: float

class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    location: Coordinates | None = None
```

Pass the inner value object as an object, not as flattened keyword arguments:

```python
domain.init()

with domain.domain_context():
    address = Address(
        street="123 Main St",
        city="San Francisco",
        location=Coordinates(latitude=37.7749, longitude=-122.4194),
    )
```

## Related

- [Aggregates with Entities](./with-entities.md)
- [value-object](../../value-object/SKILL.md): Detailed value object documentation
- [Anti-patterns](./anti-patterns.md): Common mistakes with value objects
