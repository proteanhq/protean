# Value Object Anti-Patterns

Each section shows a mistake made with value objects, then the correct form.

## Primitive Obsession

### Anti-Pattern: Flattening to Primitives

**❌ Bad: Using primitives everywhere**
```python
# fragment
class Order(Aggregate):
    customer_id: String(required=True)

    # Flattened money
    total_amount: Decimal(precision=19, scale=4)
    total_currency: String()

    # Flattened address
    shipping_street: String()
    shipping_city: String()
    shipping_state: String()
    shipping_postal_code: String()
    shipping_country: String()
```

Validation and rules for the amount and the address get repeated wherever the fields are used.

**✅ Good: Using value objects**
```python
from decimal import Decimal as D
from protean.fields import ValueObject as ValueObjectField


class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class Address(ValueObject):
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total = ValueObjectField(Money, required=True)
    shipping_address = ValueObjectField(Address, required=True)
```

## Attempting to Modify Immutable Objects

### Anti-Pattern: Trying to Change Value Objects

**❌ Bad: Modifying value object attributes**
```python
import pytest

from protean.exceptions import IncorrectUsageError

total = Money(currency="USD", amount=D("100.00"))

# Assigning to a value object's attribute raises IncorrectUsageError
with pytest.raises(IncorrectUsageError):
    total.amount = D("200.00")

with pytest.raises(IncorrectUsageError):
    total.currency = "EUR"
```

**✅ Good: Replacing entire value object**

The [end of this page](#a-runnable-example) has a runnable example. It declares its own `Money`, `Address` and `Order`, then replaces an `Order`'s `total` with a new `Money` instance.

A value object method that returns a new instance works the same way: `order.total = order.total.multiply(D("0.9"))`. See [Anemic Value Objects](#anemic-value-objects) for such a method.

### Anti-Pattern: Methods That Modify Self

**❌ Bad: Modifying self in methods**
```python
# fragment
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def add(self, other: "Money") -> "Money":
        # Wrong! Trying to modify self
        self.amount += other.amount
        return self
```

**✅ Good: Methods return new instances**
```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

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
    id: Auto(identifier=True)  # Error! Value objects can't have identity
    street: String(required=True)
    city: String(required=True)
```

**❌ Bad: Marking fields as identifier**
```python
# fragment
class Email(ValueObject):
    address: String(identifier=True)  # Error!
```

**❌ Bad: Marking fields as unique**
```python
# fragment
class PhoneNumber(ValueObject):
    number: String(unique=True)  # Error!
```

Registering any of these raises `IncorrectUsageError`. A value object is identified by its attributes alone.

**✅ Good: If you need identity, use an Entity**
```python
class ContactMethod(Entity, part_of="Customer"):
    # Entities can have identity
    contact_id: String(identifier=True)
    email: String(required=True)
    phone: String()
```

## Anemic Value Objects

### Anti-Pattern: Value Objects Without Behavior

**❌ Bad: Just data, no behavior**
```python
# fragment
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    # No methods!


# Business logic scattered across aggregates
class Order(Aggregate):
    total = ValueObjectField(Money)

    def calculate_discount(self, percentage: D) -> Money:
        # Logic that should be in Money
        discounted_amount = self.total.amount * (1 - percentage)
        return Money(
            currency=self.total.currency,
            amount=discounted_amount
        )
```

**✅ Good: Value objects with behavior**
```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def multiply(self, factor: int | D) -> "Money":
        return Money(
            currency=self.currency,
            amount=(self.amount * factor).quantize(D("0.0001"))
        )

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(
            currency=self.currency,
            amount=self.amount + other.amount
        )


class Order(Aggregate):
    total = ValueObjectField(Money)

    def calculate_discount(self, percentage: D) -> Money:
        # Use value object's behavior
        return self.total.multiply(1 - percentage)
```

## Value Objects Referencing Entities

### Anti-Pattern: Value Objects with Entity References

**❌ Bad: Referencing entities**
```python
# fragment
class OrderSummary(ValueObject):
    order_id: String()  # Reference to Order entity
    customer_id: String()  # Reference to Customer entity
    total: Decimal(precision=19, scale=4)

    # This couples VO to entities - wrong!
```

The value object now depends on the lifecycle of the entities it names. In the version below, the aggregate holds the identifiers.

**✅ Good: Self-contained value objects**
```python
class Money(ValueObject):
    # Self-contained, no entity references
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class Order(Aggregate):
    # Aggregate contains VOs and entity references
    order_id: String(identifier=True)
    customer_id: Identifier(required=True)  # Another aggregate, held by id
    total = ValueObjectField(Money)
```

## Missing Validation

### Anti-Pattern: No Validation in Value Objects

**❌ Bad: Accepting invalid values**
```python
# fragment
class Email(ValueObject):
    address: String(max_length=254)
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
    address: String(
        max_length=254,
        required=True,
        validators=[RegexValidator(r"^[^@\s]+@[^@\s]+$", message="Invalid email address")]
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
    name: String()
    email: String()
    # Customers have identity! Should be entity/aggregate
```

**Signals it should be entity:**
- Has lifecycle (created, updated, deleted)
- Identity matters more than attributes
- Two customers with same name are different people

**✅ Good: Use aggregate or entity**
```python
class Customer(Aggregate):
    customer_id: String(identifier=True)
    name: String()
    email = ValueObjectField(Email)  # Email is VO, Customer is aggregate
```

### Anti-Pattern: Entity Should Be Value Object

**❌ Bad: Using entity when no identity needed**
```python
# fragment
class Money(Entity, part_of="Order"):
    id: Auto(identifier=True)  # Money doesn't need identity!
    currency: String()
    amount: Decimal(precision=19, scale=4)
```

**Signals it should be value object:**
- No meaningful identity
- Two instances with same values are the same
- Immutable by nature
- Descriptive, not behavioral with state

**✅ Good: Use value object**
```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)
```

## Over-nesting Value Objects

### Anti-Pattern: Too Many Nesting Levels

**❌ Bad: Excessive nesting**
```python
# fragment
class Unit(ValueObject):
    number: String()


class Floor(ValueObject):
    unit = ValueObjectField(Unit)


class Building(ValueObject):
    floor = ValueObjectField(Floor)


class Street(ValueObject):
    building = ValueObjectField(Building)


class Address(ValueObject):
    street = ValueObjectField(Street)  # 5 levels deep!
```

Every level adds a constructor call or a nested dict when you build the address, and code that reads the unit number reaches through five attributes.

**✅ Good: Reasonable nesting (2-3 levels max)**
```python
class StreetAddress(ValueObject):
    street_number: String(required=True)
    street_name: String(required=True)
    unit: String()  # Flattened


class Address(ValueObject):
    street_address = ValueObjectField(StreetAddress)
    city: String(required=True)
    state: String(required=True)
    postal_code: String(required=True)
```

## Not Using Value Object Methods

### Anti-Pattern: Reimplementing VO Logic

**❌ Bad: Duplicating VO behavior in aggregate**
```python
# fragment
class Order(Aggregate):
    line_items = HasMany("LineItem")

    def calculate_total(self) -> D:
        # Reimplementing Money logic
        total = D("0")
        for item in self.line_items:
            total += item.unit_price.amount * item.quantity
        return total
```

**✅ Good: Using VO methods**

This example uses the `Money` class with `multiply` and `add` from [Anemic Value Objects](#anemic-value-objects).

```python
class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Order(Aggregate):
    line_items = HasMany(LineItem)

    def calculate_total(self) -> Money:
        # Using Money's methods
        if not self.line_items:
            return Money(currency="USD", amount=D("0"))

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
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Invalid")  # Too vague!
```

**✅ Good: Clear, specific errors**
```python
class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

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
from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject

domain = Domain()


class Money(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class Address(ValueObject):
    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total = ValueObjectField(Money, required=True)
    shipping_address = ValueObjectField(Address, required=True)


domain.init()

with domain.domain_context():
    order = Order(
        customer_id="CUST-001",
        total=Money(currency="USD", amount=D("100.00")),
        shipping_address=Address(
            street="123 Main St",
            city="Boston",
            state="MA",
            postal_code="02101",
            country="USA",
        ),
    )

    # Create new instance and replace
    order.total = Money(currency="USD", amount=D("200.00"))
```

## Related

- [Equality and Immutability](./equality-and-immutability.md): Core concepts
- [Value Objects with Methods](./with-methods.md): Adding behavior
- [Value Objects with Validation](./with-validation.md): Validation patterns
- [Deciding Between Elements](https://docs.proteanhq.com/concepts/building-blocks/choosing-element-types/): When to use VOs vs Entities
