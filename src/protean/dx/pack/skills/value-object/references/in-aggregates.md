# Value Objects in Aggregates

An aggregate holds a value object in a field annotated with the value object class, builds new value objects in its methods, and replaces a value object whole to change it.

## Code

The complete implementation is in [assets/value_object_in_aggregate/domain.py](../assets/value_object_in_aggregate/domain.py).

## Walkthrough

### Basic Embedding

```python
from decimal import Decimal

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: Decimal = field(precision=19, scale=4, default=Decimal(0))

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def subtract(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot subtract different currencies")
        return Money(currency=self.currency, amount=self.amount - other.amount)

    def multiply(self, factor: int) -> "Money":
        return Money(currency=self.currency, amount=self.amount * factor)


class Order(Aggregate):
    """Order aggregate with Money value object."""
    order_number: str = field(identifier=True, max_length=50)
    total_amount: Money
    status: str = field(max_length=20, default="pending")
```

The rest of this page reuses this `Money` class.

### Multiple Value Objects

An aggregate can hold several value objects, and the same value object type more than once, such as an `Order` with both `shipping_address: Address` and `billing_address: Address`. The rest of this page reuses this `Address`:

```python
class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)
```

### Value Objects in Aggregate Methods

```python
from decimal import Decimal


class OrderLine(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Order(Aggregate):
    line_items: list[OrderLine] = field(default_factory=list)
    total_amount: Money
    status: str = field(max_length=20, default="pending")

    def calculate_total(self) -> Money:
        """
        Calculate order total using value object operations.

        Demonstrates how aggregates work with value objects
        to implement domain rules.
        """
        if not self.line_items:
            return Money(currency="USD", amount=Decimal("0"))

        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)

        return total

    def confirm_order(self):
        """Confirm order and update total."""
        if self.status != "pending":
            raise ValueError(f"Cannot confirm order in status: {self.status}")

        # Use value object in business logic
        self.total_amount = self.calculate_total()
        self.status = "confirmed"
```

### Replacing Value Objects (Immutability)

```python
class Order(Aggregate):
    shipping_address: Address
    status: str = field(max_length=20, default="pending")

    def update_shipping_address(self, new_address: Address):
        """
        Update shipping address.

        Business rule: Cannot update shipped orders.
        Value objects are replaced, not modified.
        """
        if self.status in ["shipped", "delivered"]:
            raise ValueError("Cannot update shipped orders")

        # Replace entire value object (immutability)
        self.shipping_address = new_address
```

The aggregate method decides when a replacement is allowed.

## Common Patterns

The examples below reuse the `Money` and `Address` value objects defined above.

### Order with Line Items and Money

The `Order` that the rest of this page builds and tests, with the `OrderLine` entity from above:

```python
from decimal import Decimal


class Order(Aggregate):
    order_number: str = field(identifier=True, max_length=50)
    customer_id: str  # Customer is another aggregate
    shipping_address: Address
    total_amount: Money
    line_items: list[OrderLine] = field(default_factory=list)

    def calculate_total(self) -> Money:
        if not self.line_items:
            return Money(currency="USD", amount=Decimal("0"))
        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)
        return total
```

### Customer with Contact Information

```python
class Email(ValueObject):
    address: str = field(max_length=254)


class PhoneNumber(ValueObject):
    country_code: str = field(max_length=5)
    number: str = field(max_length=15)

    @property
    def full_number(self) -> str:
        return f"{self.country_code}{self.number}"


class Customer(Aggregate):
    customer_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)

    # Multiple value objects for different purposes
    email: Email
    phone: PhoneNumber | None = None
    shipping_address: Address
    billing_address: Address | None = None

    def update_email(self, new_email: Email):
        """Update customer email with validation."""
        # Email VO ensures validation
        self.email = new_email

    def use_shipping_for_billing(self):
        """Set billing address same as shipping."""
        self.billing_address = self.shipping_address
```

### Product with Dimensions and Price

```python
from decimal import Decimal


class Dimensions(ValueObject):
    length: float = field(min_value=0)
    width: float = field(min_value=0)
    height: float = field(min_value=0)
    weight: float = field(min_value=0)

    @property
    def volume(self) -> float:
        return self.length * self.width * self.height


class Product(Aggregate):
    sku: str = field(identifier=True, max_length=50)
    name: str = field(max_length=200)
    description: str | None = field(max_length=2000, default=None)

    # Value objects for complex attributes
    price: Money
    dimensions: Dimensions | None = None

    def calculate_shipping_cost(self) -> Money:
        """Calculate shipping based on dimensions."""
        if not self.dimensions:
            # Default flat rate
            return Money(currency=self.price.currency, amount=Decimal("10.00"))

        # Rate based on volume. Volume is a float; convert it before
        # mixing it with money, and round to cents.
        volume = Decimal(str(self.dimensions.volume))
        rate = Decimal("0.05")  # per cubic unit

        shipping_amount = (volume * rate).quantize(Decimal("0.01"))
        return Money(
            currency=self.price.currency,
            amount=max(shipping_amount, Decimal("5.00"))  # Minimum $5
        )
```

### Account with Balance and Transactions

```python
class Account(Aggregate):
    account_number: str = field(identifier=True, max_length=50)
    account_type: str = field(max_length=50)
    balance: Money

    def deposit(self, amount: Money):
        """Add funds to account."""
        self.balance = self.balance.add(amount)

    def withdraw(self, amount: Money):
        """Remove funds from account."""
        # Business rule: no overdraft
        new_balance = self.balance.subtract(amount)
        if new_balance.amount < 0:
            raise ValueError("Insufficient funds")
        self.balance = new_balance

    def transfer_to(self, other_account: "Account", amount: Money):
        """Transfer funds to another account."""
        self.withdraw(amount)
        other_account.deposit(amount)
```

## Initialization Patterns

Creating an aggregate needs an initialized domain and an active domain context. Pass a value object field as a whole object, as the [example at the end of this page](#a-runnable-example) shows. A keyword named after a column instead raises `ValidationError`. If a value object holds another value object, pass the inner one as an object too.

## Testing Aggregates with Value Objects

```python
from decimal import Decimal

import pytest


def build_order() -> Order:
    return Order(
        order_number="ORD-001",
        customer_id="CUST-123",
        shipping_address=Address(
            street="123 Main St",
            city="Boston",
            state="MA",
            postal_code="02101",
            country="USA"
        ),
        total_amount=Money(currency="USD", amount=Decimal("100.00"))
    )


def test_order_creation():
    order = build_order()

    assert order.total_amount.amount == Decimal("100.00")
    assert order.shipping_address.city == "Boston"

def test_order_calculate_total():
    order = build_order()
    order.line_items.append(
        OrderLine(
            product_id="PROD-001",
            quantity=2,
            unit_price=Money(currency="USD", amount=Decimal("50.00"))
        )
    )

    total = order.calculate_total()
    assert total.amount == Decimal("100.00")
    assert total.currency == "USD"

def test_cannot_modify_value_object():
    order = build_order()

    with pytest.raises(IncorrectUsageError):
        order.total_amount.amount = Decimal("200.00")

    # Correct way: replace entire value object
    order.total_amount = Money(currency="USD", amount=Decimal("200.00"))
    assert order.total_amount.amount == Decimal("200.00")
```

These tests run inside a domain context, which the test setup provides.

## A runnable example

Every class on this page is declared above. Initialize the domain. Then build an `Order` with complete value objects.

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    order = Order(
        order_number="ORD-001",
        customer_id="CUST-123",
        shipping_address=Address(
            street="123 Main St",
            city="Boston",
            state="MA",
            postal_code="02101",
            country="USA"
        ),
        total_amount=Money(currency="USD", amount=Decimal("100.00"))
    )
```

## Common Mistakes

**Missing required value objects** ❌
```python
# fragment
# If VO is required, don't allow None
class Order(Aggregate):
    # Bad: Optional when it should be required
    total_amount: Money | None = None

    # Good: Explicitly required
    total_amount: Money
```

## Related

- [Value Objects in Entities](./in-entities.md): Using VOs in entities
- [Nested Value Objects](./nested-value-objects.md): Composition patterns
- [Value Objects with Methods](./with-methods.md): VO behavior
- [../aggregate/SKILL.md](../../aggregate/SKILL.md): Aggregate skill
