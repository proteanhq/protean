# Command Anti-Patterns

The examples below use these aggregates and value object:

```python
class Order(Aggregate):
    customer_id: String(required=True)
    status: String(default="DRAFT")

    def place(self):
        self.status = "PLACED"

class Inventory(Aggregate):
    product_id: String(required=True)

class Product(Aggregate):
    name: String(required=True)

class Money(ValueObject):
    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, default="USD")
```

## 1. Using Past-Tense Verbs Instead of Imperative

### Wrong

```python
# fragment
class OrderPlaced(
    Command,
    part_of="Order",
):  # Past-tense - this is an EVENT, not a command!
    order_id: Identifier(required=True)
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):  # Imperative - describes the intent to act
    order_id: Identifier(required=True)
```

## 2. Not Associating Commands with Aggregates

### Wrong

```python
# fragment
class PlaceOrder(Command):
    order_id: Identifier(required=True)
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
```

`domain.init()` raises `IncorrectUsageError` for a command without `part_of`.

## 3. Including Entities in Commands

### Wrong

```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: String(required=True)
    quantity: Integer(required=True)

class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    items = HasMany(LineItem)  # Wrong! Can't include entities
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    items: List()  # Serialize entity data as dictionaries
    # Or use value objects
    total = ValueObjectField(Money)
```

## 4. Including Too Much Data

### Wrong

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    # Including entire customer profile when only ID is needed
    customer_name: String()
    customer_email: String()
    customer_phone: String()
    customer_address: String()
    customer_birth_date: String()
    # ... 20 more customer fields
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: String(required=True)  # Just the ID
    total_amount: Decimal(precision=19, scale=4, required=True)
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
# Command: what should happen (imperative)
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: String(required=True)

# Event: what happened (past-tense)
class OrderPlaced(Event, part_of="Order"):
    order_id: String(required=True, identifier=True)
    placed_at: DateTime(required=True)
```

## 8. Forgetting Required Fields

### Wrong

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier()  # Should be required!
    customer_id: String()  # Should be required!
```

### Correct

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: String(required=True)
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
    order_id: Identifier(required=True)
    field_name: String()
    new_value: String()
```

### Correct

```python
class CancelOrder(Command, part_of="Order"):  # Specific action
    order_id: Identifier(required=True)
    reason: String(required=True)

class ShipOrder(Command, part_of="Order"):  # Specific action
    order_id: Identifier(required=True)
    tracking_number: String(required=True)
```

## 10. Not Specifying part_of for Concrete Commands

### Wrong

```python
# fragment
class AbstractEntityCommand(Command, abstract=True):
    entity_id: Identifier(required=True)

class CreateProduct(AbstractEntityCommand):  # Missing part_of! Not abstract, so needs aggregate
    name: String(required=True)
```

### Correct

```python
class AbstractEntityCommand(Command, abstract=True):
    entity_id: Identifier(required=True)

class CreateProduct(AbstractEntityCommand, part_of="Product"):  # Concrete commands need part_of
    name: String(required=True)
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
