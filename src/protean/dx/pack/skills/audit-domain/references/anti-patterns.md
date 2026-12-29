# Anti-Patterns Catalog

Anti-patterns found in Protean codebases, with a bad and a good version of each, grouped by how commonly they appear.

## Tier 1: Almost Universal

These appear in nearly every codebase that hasn't been through a design review.

### The "Controller Handler"

Handler does everything: validates, calculates, constructs, persists, and coordinates:

```python
# fragment
# Bad: handler is a controller
@handle(PlaceOrder)
def place_order(self, command):
    if not command.items:
        raise ValidationError("Empty order")
    total = sum(i.price * i.qty for i in command.items)
    if total > MAX_ORDER:
        raise ValidationError("Too expensive")
    order = Order(customer_id=command.customer_id, total=total, status="PLACED")
    current_domain.repository_for(Order).add(order)
```

```python
from typing import Any


class PlaceOrder(Command, part_of="Order"):
    customer_id: str = field(max_length=36)
    items: list[dict[str, Any]] = field(default_factory=list)


# Good: handler orchestrates, aggregate owns logic
class OrderCommandHandler(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)
    def place_order(self, command):
        order = Order(customer_id=command.customer_id)
        order.place(items=command.items)
        current_domain.repository_for(Order).add(order)
        return order.id
```

### Primitive Obsession

Using raw fields where value objects should model domain concepts:

```python
# fragment
# Bad: raw fields
class Order:
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    total_currency: str = field(max_length=3, default="USD")
    shipping_street: str | None = field(max_length=100, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_zip: str | None = field(max_length=100, default=None)
```

```python
from decimal import Decimal

from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    zip_code: str = field(max_length=20)


# Good: value objects
class Order(Aggregate):
    total: Money | None = None
    shipping_address: Address | None = None
```

### The "Anemic Aggregate"

Aggregate is just a data container with no behavior:

```python
# fragment
from decimal import Decimal


# Bad: anemic: no methods, no invariants
class Order(Aggregate):
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="DRAFT")
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

```python
# Good: rich: has behavior and rules
class Order(Aggregate):
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="DRAFT")
    total: Money | None = None

    def place(self, items):
        # Business logic lives here
        ...

    @invariant.post
    def total_must_not_exceed_limit(self):
        ...
```

## Tier 2: Common in Growing Codebases

These appear when the codebase grows beyond the initial design.

### Transaction Boundary Violation

Modifying multiple aggregates in one handler:

```python
# fragment
# Bad: two aggregates in one transaction
@handle(PlaceOrder)
def place_order(self, command):
    order = Order.create(...)
    current_domain.repository_for(Order).add(order)
    # Violates: one aggregate per transaction
    inventory = current_domain.repository_for(Inventory).get(command.product_id)
    inventory.reduce(command.quantity)
    current_domain.repository_for(Inventory).add(inventory)
```

The fix keeps each handler to one aggregate. Order's own event handler reacts to `OrderPlaced` and sends a command, and Inventory's command handler changes Inventory. Events are delivered at least once, so the command carries the order id and Inventory's handler returns without changes for an order it has already reserved stock for:

```python
class Inventory(Aggregate):
    available: int = 0
    reserved: int = 0
    reserved_order_ids: list[str] = field(default_factory=list)

    def reserve(self, order_id, quantity):
        self.available -= quantity
        self.reserved += quantity
        self.reserved_order_ids = [*self.reserved_order_ids, order_id]


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    product_id: str
    quantity: int


class ReserveStock(Command, part_of="Inventory"):
    order_id: str
    product_id: str
    quantity: int


# Good: events for cross-aggregate coordination
class OrderCommandHandler(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)
    def place_order(self, command):
        order = Order.create(...)  # Raises OrderPlaced event
        current_domain.repository_for(Order).add(order)
        return order.id


# Order's event handler reacts and hands off with a command
class OrderEventHandler(EventHandler, part_of="Order"):
    @handle(OrderPlaced)
    def reserve_inventory(self, event):
        current_domain.process(
            ReserveStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of="Inventory"):
    @handle(ReserveStock)
    def reserve_stock(self, command):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        if command.order_id in inventory.reserved_order_ids:
            return  # already reserved for this order
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)
```

### God Aggregate

One aggregate doing everything. Detection is SKILL.md category 4: `check` reports `AGGREGATE_TOO_LARGE` for too many child entities, and field and method counts need a reading of the code:

```python
# fragment
# Bad: Order handles ordering, shipping, payment, and notifications
class Order(Aggregate):
    # 20+ fields
    # 15+ methods
    # Mix of ordering, shipping, payment logic
```

```python
# Good: separate aggregates per bounded context
class Order(Aggregate): ...      # Ordering only

class Shipment(Aggregate): ...   # Fulfillment only

class Payment(Aggregate): ...    # Payments only
```

### Missing Events

Direct function calls instead of event-driven communication:

```python
# fragment
# Bad: direct call
def complete_order(order_id):
    order = repo.get(order_id)
    order.complete()
    repo.add(order)
    send_email(order.customer_email)  # Tight coupling
    update_analytics(order)            # More coupling
```

```python
class CompleteOrder(Command, part_of="Order"):
    order_id: str


class OrderCompleted(Event, part_of="Order"):
    order_id: str


# Good: event-driven
class CompleteOrderHandler(CommandHandler, part_of="Order"):
    @handle(CompleteOrder)
    def complete_order(self, command):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.complete()  # Raises OrderCompleted event
        repo.add(order)


# Separate handlers react
class OrderConfirmations(EventHandler, part_of="Order"):
    @handle(OrderCompleted)
    def send_confirmation(self, event): ...


class OrderAnalytics(EventHandler, part_of="Order"):
    @handle(OrderCompleted)
    def update_analytics(self, event): ...
```

## Tier 3: Subtle Issues

These are harder to spot but indicate architectural drift.

### Validation Duplication

Same rule checked in multiple places:

```python
# fragment
# Bad: validated in endpoint AND handler AND aggregate
@app.post("/orders")
def create_order(request):
    if request.quantity <= 0:  # Validation #1
        return {"error": "bad quantity"}
    ...

@handle(PlaceOrder)
def place_order(self, command):
    if command.quantity <= 0:  # Validation #2 (duplicate)
        raise ValueError(...)
    ...

@invariant.post
def quantity_must_be_positive(self):  # Validation #3 (duplicate)
    if self.quantity <= 0:
        raise ValidationError({"quantity": ["Quantity must be positive"]})
```

```python
# Good: validate once, at the right layer
class OrderLine(Aggregate):
    # Field constraint handles basic validation
    quantity: int = field(min_value=1)

    # Invariant handles complex business rules
    @invariant.post
    def total_within_limit(self): ...
```

### Mock-Heavy Tests

Tests that mock domain internals instead of using real objects:

```python
# fragment
# Bad: mocking everything
def test_place_order():
    mock_repo = Mock()
    mock_repo.get.return_value = Order(status="DRAFT")
    with patch("app.handlers.current_domain") as mock_domain:
        mock_domain.repository_for.return_value = mock_repo
        OrderHandler().place_order(PlaceOrder(...))
    mock_repo.add.assert_called_once()
```

```python
# Good: real objects with in-memory adapters. The test conftest sets
# command_processing to "sync", so process() returns the handler's result.
def test_place_order():
    order_id = domain.process(PlaceOrder(customer_id="c-1", items=[{"sku": "A1"}]))
    order = domain.repository_for(Order).get(order_id)
    assert order.status == "PLACED"
```

## Related

- [detection-heuristics.md](detection-heuristics.md): How to find these programmatically
- [report-template.md](report-template.md): How to present findings
