# Instance Methods Pattern

A domain service with instance methods offers several named business operations, such as `place_order()` and `cancel_order()`, on the same set of aggregates. A service that starts as a callable class and grows a second operation moves to this pattern.

## Code

The complete implementation is in [assets/domain_service_instance_methods/domain.py](../assets/domain_service_instance_methods/domain.py).

## Walkthrough

### Multiple methods

The service works on these aggregates. `Order.confirm()` and `Order.cancel()` raise events with the items, so the inventory can reserve or release stock later, when an event handler issues it a command:

```python
from decimal import Decimal
from typing import Any

from protean import Aggregate, DomainService, Entity, Event
from protean.exceptions import ValidationError


class OrderConfirmed(Event, part_of="Order"):
    order_id: str
    items: list[dict[str, Any]] = field(default_factory=list)

class OrderCancelled(Event, part_of="Order"):
    order_id: str
    items: list[dict[str, Any]] = field(default_factory=list)

class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)
    status: str = field(max_length=20, default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"
        self.raise_(OrderConfirmed(order_id=self.id, items=self._item_quantities()))

    def cancel(self):
        self.status = "CANCELLED"
        self.raise_(OrderCancelled(order_id=self.id, items=self._item_quantities()))

    def _item_quantities(self):
        return [
            {"product_id": item.product_id, "quantity": item.quantity}
            for item in self.items
        ]

class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int
    price: Decimal = field(precision=19, scale=4, default=Decimal(0))

class Inventory(Aggregate):
    product_id: str
    quantity: int = 0
```

Each method represents a distinct business operation. Each one changes only the order:

```python
class OrderPlacementService(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, inventories)
        self.order = order
        self.inventories = inventories

    def place_order(self):
        # Check the stock, then confirm. The inventory reserves later.
        self._check_stock()
        self.order.confirm()

    def cancel_order(self):
        # Cancel. The inventory releases the stock later.
        self.order.cancel()

    def _check_stock(self):
        stock = {i.product_id: i.quantity for i in self.inventories}
        # Lines for the same product draw on the same stock, so add them up.
        ordered: dict[str, int] = {}
        for item in self.order.items:
            ordered[item.product_id] = ordered.get(item.product_id, 0) + item.quantity
        for product_id, quantity in ordered.items():
            if stock.get(product_id, 0) < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})
```

The stock check applies to `place_order` only, so it is a `_` helper. A `@invariant.pre` method would run before `cancel_order` too.

### Invocation

```python
domain.init()

with domain.domain_context():
    order = Order(
        customer_id="CUST-1",
        items=[OrderItem(product_id="PROD-1", quantity=2, price=10.0)],
    )
    inventory = Inventory(product_id="PROD-1", quantity=10)

    service = OrderPlacementService(order, [inventory])
    service.place_order()

    assert order.status == "CONFIRMED"
    assert inventory.quantity == 10  # read by the service, not changed

    service.cancel_order()
    assert order.status == "CANCELLED"
```

## Important: Private methods

Protean wraps every public instance method and `__call__` with the invariant checks: pre invariants run before it, post invariants after it. A method whose name starts with `_` is not wrapped, so prefix internal helpers with `_`:

```python
# fragment
class OrderPlacementService:
    def place_order(self):
        total = self._calculate_total()  # private helper
        ...

    def _calculate_total(self):  # underscore prevents invariant wrapping
        return sum(item.quantity * item.price for item in self.order.items)
```

Without the underscore prefix, `calculate_total` is wrapped like any public method. Calling it from `place_order` runs every invariant again around the helper, against the state `place_order` has reached so far. If that half-finished state breaks an invariant, the helper raises `ValidationError` and `place_order` stops there. An invariant that calls a public helper is different: the helper's wrapper runs the invariant again, which calls the helper again, until Python's recursion limit stops the calls.

## Related
- [Callable class pattern](./callable-class.md): Single-operation alternative
- [Class methods pattern](./class-methods.md): Stateless alternative
- [Invariants](./invariants.md): Pre/post validation details
