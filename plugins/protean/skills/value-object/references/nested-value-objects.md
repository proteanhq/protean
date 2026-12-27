# Nested Value Objects

A value object can hold other value objects through `ValueObject` fields, several levels deep. Each level stays immutable.

## Code

The complete implementation is in [assets/value_object_nested/domain.py](../assets/value_object_nested/domain.py).

## Walkthrough

### Simple Nesting

```python
from decimal import Decimal as D

from protean import Aggregate, ValueObject

from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import ValueObject as ValueObjectField


class Coordinates(ValueObject):
    """Geographic coordinates value object."""
    latitude: Float(required=True, min_value=-90.0, max_value=90.0)
    longitude: Float(required=True, min_value=-180.0, max_value=180.0)


class Address(ValueObject):
    """Address containing nested Coordinates."""
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)
    coordinates = ValueObjectField(Coordinates)  # Nested value object
```

### Multiple Nesting Levels

```python
class ContactInfo(ValueObject):
    """Contact information with multiple levels of nesting."""
    email: String(required=True, max_length=254)
    phone: String(required=True, max_length=20)
    address = ValueObjectField(Address)  # Address contains Coordinates
```

### Multiple Nested Value Objects of Same Type

```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class PriceWithTax(ValueObject):
    """Price breakdown with multiple Money instances."""
    base_price = ValueObjectField(Money, required=True)
    tax_amount = ValueObjectField(Money, required=True)
    total_price = ValueObjectField(Money, required=True)
```

Each field gives the one `Money` type its own meaning. Nothing in `PriceWithTax` checks that the three amounts share a currency. That check needs an `@invariant.post`.

## Initialization Patterns

### Do Not Flatten Into a Value Object

A value object's constructor accepts only its own fields. Flattened keyword arguments such as `coordinates_latitude=` fail:

```python
try:
    Address(
        street="456 Market Street",
        city="San Francisco",
        state="CA",
        postal_code="94102",
        country="USA",
        coordinates_latitude=37.7749,
        coordinates_longitude=-122.4194
    )
except ValidationError as exc:
    print(exc.messages)  # coordinates_latitude: Extra inputs are not permitted
```

An aggregate or entity also rejects a flattened keyword for a value object field it holds directly, such as `shipping_address_city` on a `Customer` that holds a `shipping_address`: Protean raises `ValidationError`. Build nested value objects as objects at every level.

### Build From a Nested Dict

A plain dict in a `ValueObject` field raises `ValidationError`, on construction and on assignment. When the data arrives as a nested dict, such as an API request body, call `from_dict` on the outer class. `from_dict` builds the value object of each nested dict, at any depth:

```python
address = Address.from_dict(
    {
        "street": "456 Market Street",
        "city": "San Francisco",
        "state": "CA",
        "postal_code": "94102",
        "country": "USA",
        "coordinates": {"latitude": 37.7749, "longitude": -122.4194},
    }
)
```

A dict that has an unknown key or lacks a required key raises `ValidationError`.

### Deep Nesting

```python
# Three levels: ContactInfo → Address → Coordinates
contact = ContactInfo(
    email="john@example.com",
    phone="+1-555-0123",
    address=Address(
        street="789 Main St",
        city="Boston",
        state="MA",
        postal_code="02101",
        country="USA",
        coordinates=Coordinates(latitude=42.3601, longitude=-71.0589),
    ),
)
```

## Common Patterns

### Money with Breakdown

This example reuses the `Money` value object defined above.

```python
class InvoiceTotal(ValueObject):
    """Invoice total with tax breakdown."""
    subtotal = ValueObjectField(Money, required=True)
    tax = ValueObjectField(Money, required=True)
    shipping = ValueObjectField(Money, required=True)
    total = ValueObjectField(Money, required=True)

    @invariant.post
    def total_must_match_components(self):
        """Ensure total equals subtotal + tax + shipping."""
        expected_total = (
            self.subtotal.amount +
            self.tax.amount +
            self.shipping.amount
        )

        if self.total.amount != expected_total:
            raise ValidationError(
                {"total": ["Total doesn't match sum of components"]}
            )
```

### Name with Parts

```python
class PersonName(ValueObject):
    """Name broken into components."""
    first_name: String(required=True, max_length=50)
    middle_name: String(max_length=50)
    last_name: String(required=True, max_length=50)
    suffix: String(max_length=10)  # Jr, Sr, III, etc.

    @property
    def full_name(self) -> str:
        parts = [self.first_name]
        if self.middle_name:
            parts.append(self.middle_name)
        parts.append(self.last_name)
        if self.suffix:
            parts.append(self.suffix)
        return " ".join(parts)


class ContactDetails(ValueObject):
    """Contact with structured name."""
    name = ValueObjectField(PersonName, required=True)
    email: String(required=True, max_length=254)
    phone: String(max_length=20)
```

## Using Nested Value Objects in Aggregates

```python
class Customer(Aggregate):
    """Customer with nested contact information."""
    customer_id: String(required=True, max_length=50, identifier=True)
    name = ValueObjectField(PersonName, required=True)
    contact = ValueObjectField(ContactDetails, required=True)
    shipping_address = ValueObjectField(Address)
    billing_address = ValueObjectField(Address)
```

Access patterns, and immutability through every level of nesting, in one example:

```python
domain.init()

with domain.domain_context():
    customer = Customer(
        customer_id="CUST-001",
        name=PersonName(first_name="John", last_name="Smith"),
        contact=ContactDetails(
            name=PersonName(first_name="John", last_name="Smith"),
            email="john@example.com",
        ),
        shipping_address=Address(
            street="123 Main St",
            city="Boston",
            state="MA",
            postal_code="02101",
            country="USA",
            coordinates=Coordinates(latitude=42.36, longitude=-71.06),
        ),
    )

# Access nested attributes
print(customer.name.full_name)
print(customer.contact.email)
print(customer.shipping_address.city)
print(customer.shipping_address.coordinates.latitude)

# Immutability cascades through all levels
address = Address(
    street="123 Main St",
    city="Boston",
    state="MA",
    postal_code="02101",
    country="USA",
    coordinates=Coordinates(latitude=42.36, longitude=-71.06)
)

# Cannot modify nested value object
try:
    address.coordinates.latitude = 50.0
except IncorrectUsageError:
    print("Nested value objects are immutable")

# Cannot modify value object itself
try:
    address.city = "New York"
except IncorrectUsageError:
    print("Value objects are immutable")

# To "change", replace entire value object
new_address = Address(
    street="456 Oak Ave",
    city="New York",
    state="NY",
    postal_code="10001",
    country="USA",
    coordinates=Coordinates(latitude=40.71, longitude=-74.01)
)
with domain.domain_context():
    customer.shipping_address = new_address  # This works
```

## Common Mistakes

**Breaking encapsulation** ❌
```python
# fragment
# Reaching too deep into nested structure
if customer.contact.address.coordinates.latitude > 40:
    # Better: Add method to appropriate level
```

## Related

- [Value Objects in Aggregates](./in-aggregates.md): Using nested VOs in aggregates
- [Value Objects with Methods](./with-methods.md): Adding behavior
- [Equality and Immutability](./equality-and-immutability.md): Core concepts
- [Anti-patterns](./anti-patterns.md): What to avoid
