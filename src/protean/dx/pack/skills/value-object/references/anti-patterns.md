# Value Object Anti-Patterns

Each section shows a mistake made with value objects, then the correct form.

## Primitive Obsession

### Anti-Pattern: Flattening to Primitives

**❌ Bad: Using primitives everywhere**
```python
# fragment
class Order(Aggregate):
    customer_id: str = field(max_length=36)

    # Flattened money
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    total_currency: str | None = field(max_length=3, default=None)

    # Flattened address
    shipping_street: str | None = field(max_length=100, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_state: str | None = field(max_length=100, default=None)
    shipping_postal_code: str | None = field(max_length=50, default=None)
    shipping_country: str | None = field(max_length=100, default=None)
```

Validation and rules for the amount and the address get repeated wherever the fields are used.

**✅ Good: Using value objects**
```python
from decimal import Decimal

from protean.fields import field


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4, min_value=0)


class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)


class Order(Aggregate):
    customer_id: str
    total: Money
    shipping_address: Address
```

## Attempting to Modify Immutable Objects

### Anti-Pattern: Trying to Change Value Objects

**❌ Bad: Modifying value object attributes**
```python
from decimal import Decimal

import pytest

from protean.exceptions import IncorrectUsageError

total = Money(currency="USD", amount=Decimal("100.00"))

# Assigning to a value object's attribute raises IncorrectUsageError
with pytest.raises(IncorrectUsageError):
    total.amount = Decimal("200.00")

with pytest.raises(IncorrectUsageError):
    total.currency = "EUR"
```

**✅ Good: Replacing entire value object**

The [end of this page](#a-runnable-example) has a runnable example. It declares its own `Money`, `Address` and `Order`, then replaces an `Order`'s `total` with a new `Money` instance.

A value object method that returns a new instance works the same way: `order.total = order.total.multiply(Decimal("0.9"))`. See [Anemic Value Objects](#anemic-value-objects) for such a method.

### Anti-Pattern: Methods That Modify Self

**❌ Bad: Modifying self in methods**
```python
# fragment
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)

    def add(self, other: "Money") -> "Money":
        # Wrong! Trying to modify self
        self.amount += other.amount
        return self
```

**✅ Good: Methods return new instances**
```python
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)

    def add(self, other: "Money") -> "Money":
        # Correct: Return new instance
        return Money(
            currency=self.currency,
            amount=self.amount + other.amount
        )
```

## Adding Identity to Value Objects

### Anti-Pattern: Identity Fields in Value Objects

**❌ Bad: Adding ID fields**
```python
# fragment
class Address(ValueObject):
    id: str = auto(identifier=True)  # Error! Value objects can't have identity
    street: str = field(max_length=200)
    city: str = field(max_length=100)
```

**❌ Bad: Marking fields as identifier**
```python
# fragment
class Email(ValueObject):
    address: str = field(identifier=True, max_length=500)  # Error!
```

**❌ Bad: Marking fields as unique**
```python
# fragment
class PhoneNumber(ValueObject):
    number: str | None = field(max_length=50, unique=True, default=None)  # Error!
```

Each of these raises `IncorrectUsageError` when the class statement runs. A value object is identified by its attributes alone.

**✅ Good: If you need identity, use an Entity**
```python
class ContactMethod(Entity, part_of="Customer"):
    # Entities can have identity
    contact_id: str = field(identifier=True, max_length=36)
    email: str = field(max_length=254)
    phone: str | None = field(max_length=20, default=None)
```

## Anemic Value Objects

### Anti-Pattern: Value Objects Without Behavior

**❌ Bad: Just data, no behavior**
```python
# fragment
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)
    # No methods!


# Business logic scattered across aggregates
class Order(Aggregate):
    total: Money | None = None

    def calculate_discount(self, percentage: Decimal) -> Money:
        # Logic that should be in Money
        discounted_amount = self.total.amount * (1 - percentage)
        return Money(
            currency=self.total.currency,
            amount=discounted_amount
        )
```

**✅ Good: Value objects with behavior**
```python
from decimal import Decimal


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)

    def multiply(self, factor: int | Decimal) -> "Money":
        return Money(
            currency=self.currency,
            amount=(self.amount * factor).quantize(Decimal("0.0001"))
        )

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(
            currency=self.currency,
            amount=self.amount + other.amount
        )


class Order(Aggregate):
    total: Money | None = None

    def calculate_discount(self, percentage: Decimal) -> Money:
        # Use value object's behavior
        return self.total.multiply(1 - percentage)
```

## Value Objects Referencing Entities

### Anti-Pattern: Value Objects with Entity Ids

**❌ Bad: Holding the ids of entities**
```python
# fragment
class OrderSummary(ValueObject):
    # The id of an Order
    order_id: str | None = field(max_length=36, default=None)
    # The id of a Customer
    customer_id: str | None = field(max_length=36, default=None)
    total: Decimal | None = field(precision=19, scale=4, default=None)

    # This couples VO to entities - wrong!
```

The value object now depends on the lifecycle of the entities it names. In the version below, the aggregate holds the identifiers.

**✅ Good: Self-contained value objects**
```python
class Money(ValueObject):
    # Self-contained, no entity ids
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)


class Order(Aggregate):
    # The aggregate holds the value objects and the ids
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str  # Another aggregate, held by id
    total: Money | None = None
```

## Missing Validation

### Anti-Pattern: No Validation in Value Objects

**❌ Bad: Accepting invalid values**
```python
# fragment
class Email(ValueObject):
    address: str | None = field(max_length=254, default=None)
    # No validation!

# Invalid emails can be created
email = Email(address="not-an-email")  # Should fail!
email = Email(address="")  # Should fail!
```

**✅ Good: Validation built-in**
```python
from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields.validators import RegexValidator


class Email(ValueObject):
    address: str = field(
        max_length=254,
        validators=[
            RegexValidator(r"^[^@\s]+@[^@\s]+$", message="Invalid email address")
        ],
    )

# Invalid emails are rejected
try:
    email = Email(address="not-an-email")
except ValidationError as exc:
    print(exc.messages)  # {'address': ['Invalid email address']}
```

## Wrong Aggregate/Entity/Value Object Choice

### Anti-Pattern: Value Object Should Be Entity

**❌ Bad: Using VO when identity matters**
```python
# fragment
class Customer(ValueObject):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=254, default=None)
    # Customers have identity! Should be entity/aggregate
```

**Signals it should be entity:**
- Has lifecycle (created, updated, deleted)
- Identity matters more than attributes
- Two customers with same name are different people

**✅ Good: Use aggregate or entity**
```python
class Customer(Aggregate):
    customer_id: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=100, default=None)
    email: Email | None = None  # Email is VO, Customer is aggregate
```

### Anti-Pattern: Entity Should Be Value Object

**❌ Bad: Using entity when no identity needed**
```python
# fragment
class Money(Entity, part_of="Order"):
    id: str = auto(identifier=True)  # Money doesn't need identity!
    currency: str | None = field(max_length=3, default=None)
    amount: Decimal | None = field(precision=19, scale=4, default=None)
```

**Signals it should be value object:**
- No meaningful identity
- Two instances with same values are the same
- Immutable by nature
- Descriptive, not behavioral with state

**✅ Good: Use value object**
```python
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)
```

## Over-nesting Value Objects

### Anti-Pattern: Too Many Nesting Levels

**❌ Bad: Excessive nesting**
```python
# fragment
class Unit(ValueObject):
    number: str | None = field(max_length=50, default=None)


class Floor(ValueObject):
    unit: Unit | None = None


class Building(ValueObject):
    floor: Floor | None = None


class Street(ValueObject):
    building: Building | None = None


class Address(ValueObject):
    street: Street | None = None  # 5 levels deep!
```

Every level adds a constructor call when you build the address, and code that reads the unit number reaches through five attributes.

**✅ Good: Reasonable nesting (2-3 levels max)**
```python
class StreetAddress(ValueObject):
    street_number: str = field(max_length=50)
    street_name: str = field(max_length=100)
    unit: str | None = field(max_length=100, default=None)  # Flattened


class Address(ValueObject):
    street_address: StreetAddress | None = None
    city: str = field(max_length=100)
    state: str = field(max_length=100)
    postal_code: str = field(max_length=20)
```

## Not Using Value Object Methods

### Anti-Pattern: Reimplementing VO Logic

**❌ Bad: Duplicating VO behavior in aggregate**
```python
# fragment
from decimal import Decimal


class Order(Aggregate):
    line_items: list["LineItem"] = field(default_factory=list)

    def calculate_total(self) -> Decimal:
        # Reimplementing Money logic
        total = Decimal("0")
        for item in self.line_items:
            total += item.unit_price.amount * item.quantity
        return total
```

**✅ Good: Using VO methods**

This example uses the `Money` class with `multiply` and `add` from [Anemic Value Objects](#anemic-value-objects).

```python
from decimal import Decimal


class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Order(Aggregate):
    line_items: list[LineItem] = field(default_factory=list)

    def calculate_total(self) -> Money:
        # Using Money's methods
        if not self.line_items:
            return Money(currency="USD", amount=Decimal("0"))

        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)

        return total
```

## Vague Error Messages

### Anti-Pattern: Unclear Validation Errors

**❌ Bad: Vague errors**
```python
# fragment
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Invalid")  # Too vague!
```

**✅ Good: Clear, specific errors**
```python
class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(
                f"Cannot add different currencies: "
                f"{self.currency} and {other.currency}"
            )
```

## A runnable example

This page declares `Money`, `Address` and `Order` more than once, each time with a different shape, to illustrate one anti-pattern at a time. The example below declares its own domain and its own classes, so it needs no class from elsewhere on the page. It shows the fix for [Attempting to Modify Immutable Objects](#attempting-to-modify-immutable-objects): initialize the domain, then replace an `Order`'s `total` with a new `Money` instance.

```python
from decimal import Decimal

from protean import Aggregate, Domain, ValueObject

domain = Domain()


class Money(ValueObject):
    currency: str = field(max_length=3)
    amount: Decimal = field(precision=19, scale=4, min_value=0)


class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)


class Order(Aggregate):
    customer_id: str
    total: Money
    shipping_address: Address


domain.init()

with domain.domain_context():
    order = Order(
        customer_id="CUST-001",
        total=Money(currency="USD", amount=Decimal("100.00")),
        shipping_address=Address(
            street="123 Main St",
            city="Boston",
            state="MA",
            postal_code="02101",
            country="USA",
        ),
    )

    # Create new instance and replace
    order.total = Money(currency="USD", amount=Decimal("200.00"))
```

## Related

- [Equality and Immutability](./equality-and-immutability.md): Core concepts
- [Value Objects with Methods](./with-methods.md): Adding behavior
- [Value Objects with Validation](./with-validation.md): Validation patterns
- [Deciding Between Elements](https://docs.proteanhq.com/concepts/building-blocks/choosing-element-types/): When to use VOs vs Entities
