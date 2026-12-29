# Anti-Patterns When Introducing Events

## The examples on this page

The examples use an `Order` and an `Inventory` aggregate, and the `ReserveStock`
command that `Inventory` handles:

```python
class Order(Aggregate):
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    status: str = field(max_length=20, default="DRAFT")


class Inventory(Aggregate):
    product_id: str = field(identifier=True, max_length=36)
    available: int = 0
    reserved_order_ids: list[str] = field(default_factory=list)

    def reserve(self, order_id: str, quantity: int) -> None:
        if self.available < quantity:
            raise ValueError("Insufficient stock")
        self.available -= quantity
        self.reserved_order_ids = [*self.reserved_order_ids, order_id]


class ReserveStock(Command, part_of="Inventory"):
    order_id: str
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
```

## Events as commands (imperative naming)

```python
# fragment
# Bad: imperative name: this is a command, not an event
class ReserveInventory(Event, part_of="Order"):
    product_id: str | None = field(max_length=36, default=None)
    quantity: int | None = None
```

```python
# Good: past tense: describes what happened
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    product_id: str | None = field(max_length=36, default=None)
    quantity: int | None = None
```

Events describe what happened. Commands describe what should happen.
The consumer decides what to do in response to the event.

## Event handler in the target aggregate's cluster

```python
# fragment
# Bad: Inventory's cluster handles Order's event. `check` reports this as
# EVENT_HANDLER_FOREIGN_EVENT.
class OrderEventsHandler(
    EventHandler,
    part_of=Inventory,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def reserve(self, event):
        inventory = current_domain.repository_for(Inventory).get(event.product_id)
        inventory.reserve(event.order_id, event.quantity)
        current_domain.repository_for(Inventory).add(inventory)
```

The handler reacts to an event that another cluster owns. Put the handler in the
cluster that owns the event, and hand off to the target aggregate with a command:

```python
# Good: the handler sits in Order's cluster and issues a command to Inventory
class InventoryReservation(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        current_domain.process(
            ReserveStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )
```

`ReserveStock` is `part_of=Inventory`, and `Inventory`'s command handler does the
write. Events are delivered at least once, so that command handler returns without
changes when the order id is already in `Inventory.reserved_order_ids` (SKILL.md
Step 4 shows the handler). For a flow with several causally dependent steps, use a
[process manager](../../process-manager/SKILL.md).

## Synchronous expectations with async processing

```python
# fragment
# Bad: expecting immediate consistency
@handle(PlaceOrder)
def place_order(self, command):
    order = Order(...)
    order.place()
    domain.repository_for(Order).add(order)
    # DON'T check inventory here: event hasn't been processed yet!
    inventory = domain.repository_for(Inventory).get(command.product_id)
    assert inventory.available < 100  # May not be true yet in async mode
```

In production (async mode), event handlers run later. Design for eventual consistency.

## Related

- [event-design-guide.md](event-design-guide.md): How to design good events, and why event flows must not be circular
