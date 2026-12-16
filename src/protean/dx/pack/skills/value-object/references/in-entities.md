# Value Objects in Entities

An entity holds value objects the same way an aggregate does, through `ValueObject` fields. The entity is reached through its parent aggregate.

## Code

The complete implementation is in [assets/value_object_in_entity/domain.py](../assets/value_object_in_entity/domain.py).

## Walkthrough

### Basic Embedding in Entity

```python
from decimal import Decimal as D

from protean import Aggregate, Entity, ValueObject

from protean.exceptions import IncorrectUsageError
from protean.fields import ValueObject as ValueObjectField


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Decimal(precision=19, scale=4, default=0)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def multiply(self, factor: int) -> "Money":
        return Money(currency=self.currency, amount=self.amount * factor)


class LineItem(Entity, part_of="Order"):
    """LineItem entity with Money value object."""
    product_id: String(required=True)
    product_name: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)

    @property
    def line_total(self) -> Money:
        """Calculate line total using Money's multiply method."""
        return self.unit_price.multiply(self.quantity)
```

The rest of this page reuses this `Money` class.

### Multiple Value Objects in Entity

```python
class Dimensions(ValueObject):
    length: Float(required=True)
    width: Float(required=True)
    height: Float(required=True)
    weight: Float(required=True)

    @property
    def volume(self) -> float:
        return self.length * self.width * self.height


class LineItem(Entity, part_of="Order"):
    """Entity with multiple value objects."""
    product_id: String(required=True)
    product_name: String(required=True)
    quantity: Integer(required=True, min_value=1)

    # Multiple value objects
    unit_price = ValueObjectField(Money, required=True)
    dimensions = ValueObjectField(Dimensions)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)

    @property
    def total_volume(self) -> float:
        if self.dimensions:
            return self.dimensions.volume * self.quantity
        return 0.0
```

### Entity in Aggregate Context

```python
class Order(Aggregate):
    """Order aggregate containing LineItem entities."""
    order_number: String(required=True, identifier=True)
    customer_id: Identifier(required=True)  # Customer is another aggregate
    line_items = HasMany(LineItem)

    def total(self) -> Money:
        """Calculate order total from line items."""
        if not self.line_items:
            return Money(currency="USD", amount=D("0"))

        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)

        return total
```

## Common Patterns

### Invoice Lines with Discounts

```python
class InvoiceLine(Entity, part_of="Invoice"):
    """Invoice line with price and optional discount."""
    description: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)
    discount = ValueObjectField(Money)  # Optional

    @property
    def subtotal(self) -> Money:
        """Calculate subtotal before discount."""
        return self.unit_price.multiply(self.quantity)

    @property
    def total(self) -> Money:
        """Calculate total after discount."""
        subtotal = self.subtotal
        if self.discount:
            if subtotal.currency != self.discount.currency:
                raise ValueError("Discount currency must match")
            return Money(
                currency=subtotal.currency,
                amount=subtotal.amount - self.discount.amount
            )
        return subtotal


class Invoice(Aggregate):
    invoice_number: String(required=True, identifier=True)
    lines = HasMany(InvoiceLine)

    def total(self) -> Money:
        if not self.lines:
            return Money(currency="USD", amount=D("0"))

        total = self.lines[0].total
        for line in self.lines[1:]:
            total = total.add(line.total)

        return total
```

### Inventory with Location

```python
class WarehouseLocation(ValueObject):
    """Location within warehouse."""
    aisle: String(required=True, max_length=10)
    shelf: String(required=True, max_length=10)
    bin: String(required=True, max_length=10)

    @property
    def full_location(self) -> str:
        return f"{self.aisle}-{self.shelf}-{self.bin}"


class InventoryItem(Entity, part_of="Inventory"):
    """Item in inventory with location."""
    sku: String(required=True, max_length=50)
    quantity: Integer(required=True, min_value=0)
    location = ValueObjectField(WarehouseLocation, required=True)

    def move_to(self, new_location: WarehouseLocation):
        """Move item to new warehouse location."""
        self.location = new_location


class Inventory(Aggregate):
    warehouse_id: String(required=True, identifier=True)
    items = HasMany(InventoryItem)

    def find_item_location(self, sku: str) -> WarehouseLocation:
        """Find where an item is located."""
        for item in self.items:
            if item.sku == sku:
                return item.location
        raise ValueError(f"SKU {sku} not found")
```

## Initialization Patterns

Creating an entity or aggregate needs an initialized domain and an active domain context. Build a `LineItem` with a complete value object, or with flattened attributes one level deep: both forms appear in the [example at the end of this page](#a-runnable-example), together with adding the entity to its aggregate.

## Replacing Value Objects in Entities

A value object field cannot be modified in place; replace it whole, as the [example at the end of this page](#a-runnable-example) does for a `LineItem`'s `unit_price`. An entity method can do the replacement too, as `InventoryItem.move_to` does above.

## Testing Entities with Value Objects

```python
import pytest


def test_line_item_total_calculation():
    item = LineItem(
        product_id="PROD-001",
        product_name="Laptop",
        quantity=3,
        unit_price=Money(currency="USD", amount=D("50.00"))
    )

    total = item.line_total
    assert total.amount == D("150.00")
    assert total.currency == "USD"
```

This test runs inside a domain context, which the test setup provides.

## Common Mistakes

**Accessing entities directly** ❌
```python
# fragment
# Bad: loading a line item on its own, outside its Order
line_item = domain.repository_for(LineItem).get(item_id)
```

**Good: Through aggregate** is part of the [runnable example](#a-runnable-example) below.

## A runnable example

Initialize the domain. Then run every domain context example on this page, in one block.

```python
domain.init()

with domain.domain_context():
    # Initialize entity with value object: complete, then by flattened attributes
    line_item = LineItem(
        product_id="PROD-001",
        product_name="Laptop",
        quantity=2,
        unit_price=Money(currency="USD", amount=D("1200.00"))
    )

    line_item = LineItem(
        product_id="PROD-001",
        product_name="Laptop",
        quantity=2,
        unit_price_currency="USD",
        unit_price_amount=D("1200.00")
    )

    # Add entity to aggregate
    order = Order(order_number="ORD-001", customer_id="CUST-123")
    order.add_line_items(
        LineItem(
            product_id="PROD-001",
            product_name="Laptop",
            quantity=1,
            unit_price=Money(currency="USD", amount=D("1200.00"))
        )
    )

    # Replacing value objects in entities: cannot modify, must replace
    try:
        line_item.unit_price.amount = D("1000.00")
    except IncorrectUsageError:
        print("Replace the value object instead")

    line_item.unit_price = Money(currency="USD", amount=D("1000.00"))

    # Good: access an entity through its aggregate, not directly
    repo = domain.repository_for(Order)
    repo.add(order)

    order = repo.get("ORD-001")
    line_item = order.line_items[0]
```

## Related

- [Value Objects in Aggregates](./in-aggregates.md): Similar patterns in aggregates
- [Value Objects with Methods](./with-methods.md): VO behavior
- [Nested Value Objects](./nested-value-objects.md): Composition
- [../entity/SKILL.md](../../entity/SKILL.md): Entity skill
