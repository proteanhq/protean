# Callable Class Pattern

A callable domain service implements `__call__` for a single business operation, with `pre` and `post` invariants around it. By convention the class name is lowercase, like a function: `place_order`.

## Code

The complete implementation is in [assets/domain_service_callable/domain.py](../assets/domain_service_callable/domain.py).

A condensed version, with the aggregates it works on. The service reads the inventory to check stock and changes only the order. `Order.confirm()` raises `OrderConfirmed` with the items, and the inventory reserves stock later, when an event handler issues it a command:

```python
from protean import Aggregate, DomainService, Entity, Event
from protean.exceptions import ValidationError

class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)
    items = List(content_type=Dict)

class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")
    status: String(default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"
        self.raise_(
            OrderConfirmed(
                order_id=self.id,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
            )
        )

class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)

class Inventory(Aggregate):
    product_id: Identifier(required=True)
    quantity: Integer(default=0)

class place_order(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, inventories)
        self.order = order
        self.inventories = inventories

    @invariant.pre
    def inventory_should_have_sufficient_stock(self):
        # Lines for the same product draw on the same stock, so add them up.
        ordered: dict[str, int] = {}
        for item in self.order.items:
            ordered[item.product_id] = ordered.get(item.product_id, 0) + item.quantity
        for product_id, quantity in ordered.items():
            inventory = next(
                (i for i in self.inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})

    def __call__(self):
        self.order.confirm()
```

## Invocation

The one-line call `place_order(order, [inventory1, inventory2])()` is equivalent to building the service and calling it in two steps: `service = place_order(order, [inventory1, inventory2])`, then `service()`, which triggers the `pre` invariants, runs `__call__`, then triggers the `post` invariants.

```python
domain.init()

with domain.domain_context():
    order = Order(
        customer_id="CUST-1",
        items=[
            OrderItem(product_id="PROD-1", quantity=2),
            OrderItem(product_id="PROD-2", quantity=1),
        ],
    )
    inventory1 = Inventory(product_id="PROD-1", quantity=10)
    inventory2 = Inventory(product_id="PROD-2", quantity=10)

    service = place_order(order, [inventory1, inventory2])
    service()  # triggers pre invariants, runs __call__, triggers post invariants

    assert order.status == "CONFIRMED"
    assert inventory1.quantity == 10  # read by the service, not changed
```

The command handler that calls the service persists only the order. The `add-domain-service-flow` skill shows the event handler and the inventory command that reserve the stock.

## Related
- [Instance methods pattern](./instance-methods.md): For multiple operations
- [Invariants](./invariants.md): Pre/post validation details
