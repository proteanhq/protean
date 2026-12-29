# Command Anti-Patterns

The examples below use these aggregates and value object:

```python
from decimal import Decimal


class Order(Aggregate):
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="DRAFT")

    def place(self):
        self.status = "PLACED"

class Inventory(Aggregate):
    product_id: str = field(max_length=36)

class Product(Aggregate):
    name: str = field(max_length=100)

class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")
```

## 1. Using Past-Tense Verbs Instead of Imperative

### Wrong

```python
# fragment
class OrderPlaced(
    Command,
    part_of="Order",
):  # Past-tense - this is an EVENT, not a command!
    order_id: str
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):  # Imperative - describes the intent to act
    order_id: str
```

## 2. Not Associating Commands with Aggregates

### Wrong

```python
# fragment
class PlaceOrder(Command):
    order_id: str
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
```

`domain.init()` raises `IncorrectUsageError` for a command without `part_of`.

## 3. Including Entities in Commands

### Wrong

```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int

class PlaceOrder(Command, part_of="Order"):
    order_id: str
    items: list[LineItem] = field(default_factory=list)  # Wrong! Can't include entities
```

### Correct

```python
from typing import Any


class PlaceOrder(Command, part_of="Order"):
    order_id: str
    # Serialize entity data as dictionaries
    items: list[Any] = field(default_factory=list)
    # Or use value objects
    total: Money | None = None
```

## 4. Including Too Much Data

### Wrong

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    # Including entire customer profile when only ID is needed
    customer_name: str | None = field(max_length=100, default=None)
    customer_email: str | None = field(max_length=254, default=None)
    customer_phone: str | None = field(max_length=100, default=None)
    customer_address: str | None = field(max_length=100, default=None)
    customer_birth_date: str | None = field(max_length=100, default=None)
    # ... 20 more customer fields
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)  # Just the ID
    total_amount: Decimal = field(precision=19, scale=4)
    # Only what's necessary to perform the action
```

The handler can look up any other data it needs.

## 5. Making Commands Mutable

### Wrong

```python
# fragment
command = PlaceOrder(order_id="123", customer_id="456", total_amount=99.99)
command.order_id = "789"  # Raises IncorrectUsageError!
```

Commands are immutable. The example at the end of this page shows the correct way: create a new instance instead of changing an existing one.

## 7. Confusing Commands with Events

A past-tense command such as `OrderWasPlaced` is an event in disguise, as in section 1. Define the command for the intent and the event for the fact:

```python
from datetime import datetime


# Command: what should happen (imperative)
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)

# Event: what happened (past-tense)
class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    placed_at: datetime
```

## 8. Forgetting Required Fields

### Wrong

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str | None = None  # Should be required!
    customer_id: str | None = field(max_length=36, default=None)  # Should be required!
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
```

## 6. Multiple Handlers for One Command

### Wrong

```python
# fragment
class OrderHandler(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        pass

class InventoryHandler(CommandHandler, part_of="Inventory"):
    @handle(PlaceOrder)  # Wrong! Same command in two handlers
    def handle_place_order(self, command):
        pass
```

### Correct

```python
class OrderHandler(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)  # One handler for this command
    def handle_place_order(self, command):
        # Process order AND raise events for other aggregates
        order = Order(id=command.order_id, customer_id=command.customer_id)
        order.place()
        domain.repository_for(Order).add(order)
        # Events will notify Inventory via event handlers
```

A command has exactly one handler. When several aggregates need to react, raise an event and let their event handlers react to it.

## 9. Generic Command Names

### Wrong

```python
class UpdateOrder(Command, part_of="Order"):  # Too generic - what update?
    order_id: str
    field_name: str | None = field(max_length=100, default=None)
    new_value: str | None = field(max_length=100, default=None)
```

### Correct

```python
class CancelOrder(Command, part_of="Order"):  # Specific action
    order_id: str
    reason: str = field(max_length=200)

class ShipOrder(Command, part_of="Order"):  # Specific action
    order_id: str
    tracking_number: str = field(max_length=50)
```

## 10. Not Specifying part_of for Concrete Commands

### Wrong

```python
# fragment
class AbstractEntityCommand(Command, abstract=True):
    entity_id: str

class CreateProduct(AbstractEntityCommand):  # Missing part_of! Not abstract, so needs aggregate
    name: str = field(max_length=100)
```

### Correct

```python
class AbstractEntityCommand(Command, abstract=True):
    entity_id: str

class CreateProduct(AbstractEntityCommand, part_of="Product"):  # Concrete commands need part_of
    name: str = field(max_length=100)
```

Only abstract commands can omit `part_of`.

## Creating a New Instance Instead of Mutating

```python
domain.init()

with domain.domain_context():
    # Commands are immutable - create a new instance instead of changing one
    command = PlaceOrder(order_id="789", customer_id="456")
```

## Related

- [Command Validation](./command-validation.md): Proper field validation
- [Command Processing](./command-processing.md): Correct processing patterns
- [Command Inheritance](./command-inheritance.md): Abstract command patterns
