# Event Handlers

DDD CQRS ES

Here is how to write the class that reacts to an [event](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md) after an aggregate changes. To learn what an event handler is responsible for, and how it differs from a projector, a subscriber and a query handler, see [Event Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md).

## Define an event handler

Subclass `EventHandler`, and name the aggregate that raises the event in `part_of`. Write a method for the event, and decorate it with `@handle`. To change another aggregate, issue a command from the method. Here an `Order` ships, and the stock in `Inventory` goes down:

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


type OrderId = str
type InventoryId = str


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    book_id: str
    quantity: int
    total_amount: int


class ReduceStock(Command, part_of="Inventory"):
    order_id: OrderId
    book_id: str
    quantity: int


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    book_id: str
    quantity: int
    total_amount: int
    status: str = field(choices=["PENDING", "SHIPPED", "DELIVERED"], default="PENDING")

    def ship_order(self):
        self.status = "SHIPPED"

        self.raise_(  # (1)
            OrderShipped(
                order_id=self.order_id,
                book_id=self.book_id,
                quantity=self.quantity,
                total_amount=self.total_amount,
            )
        )


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: str
    in_stock: int
    applied_order_ids: list[OrderId] = field(default_factory=list)

    def reduce_stock(self, order_id: OrderId, quantity: int) -> None:
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class ManageInventory(EventHandler, part_of=Order):  # (2)
    @handle(OrderShipped)
    def reduce_stock_level(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                book_id=event.book_id,
                quantity=event.quantity,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReduceStock)
    def reduce_stock(self, command: ReduceStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)

        if command.order_id in inventory.applied_order_ids:  # (3)
            return

        inventory.reduce_stock(command.order_id, command.quantity)  # (4)
        repo.add(inventory)


domain.init()
with domain.domain_context():
    # Persist Order
    order = Order(book_id="book-1", quantity=10, total_amount=100)
    domain.repository_for(Order).add(order)

    # Persist Inventory
    inventory = Inventory(book_id="book-1", in_stock=100)
    domain.repository_for(Inventory).add(inventory)

    # Ship Order
    order.ship_order()
    domain.repository_for(Order).add(order)

    # Verify that Inventory Level has been reduced
    stock = domain.repository_for(Inventory).get(inventory.inventory_id)
    print(stock.to_dict())
    assert stock.in_stock == 90

    # A repeated delivery of the same order leaves the stock alone
    domain.process(ReduceStock(order_id=order.order_id, book_id="book-1", quantity=10))
    assert domain.repository_for(Inventory).get(inventory.inventory_id).in_stock == 90
```

1. `Order` raises `OrderShipped` when the order ships.
1. The handler is part of `Order`, the aggregate that owns `OrderShipped`. It issues a `ReduceStock` command, and the command handler of `Inventory` does the write. This example sets `command_processing` to `"sync"`, so the command runs inside the event handler's Unit of Work and commits with it. With async command processing, the command runs later in its own transaction.
1. The command carries the order id from the event. The same `OrderShipped` can arrive twice. `Inventory` records the order ids it has applied, and the command handler returns without changes when it finds this one.
1. The command handler calls the aggregate's `reduce_stock()` method.

Ship an order, and the stock goes down by the quantity of the order:

```
In [1]: order = Order(book_id="book-1", quantity=10, total_amount=100)

In [2]: domain.repository_for(Order).add(order)
Out[2]: <Order: Order object (order_id: 635014d2-0471-49d9-bcdc-cc7f180d166f)>

In [3]: inventory = Inventory(book_id="book-1", in_stock=100)

In [4]: domain.repository_for(Inventory).add(inventory)
Out[4]: <Inventory: Inventory object (inventory_id: 79380336-c485-463a-af8d-6508e28eed13)>

In [5]: order.ship_order()

In [6]: domain.repository_for(Order).add(order)
Out[6]: <Order: Order object (order_id: 635014d2-0471-49d9-bcdc-cc7f180d166f)>

In [7]: stock = domain.repository_for(Inventory).get(inventory.inventory_id)

In [8]: stock.to_dict()
Out[8]: {
 'inventory_id': '79380336-c485-463a-af8d-6508e28eed13',
 'book_id': 'book-1',
 'in_stock': 90,
 'applied_order_ids': ['635014d2-0471-49d9-bcdc-cc7f180d166f'],
 '_version': 1
 }
```

When one event starts several steps that depend on each other, use a [process manager](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md).

The EventHandler reference lists every class keyword.

## Handle events with `@handle`

Import `handle` from `protean`:

```
from protean import Aggregate, Command, CommandHandler, Event, EventHandler, handle
```

Pass one event class to each `@handle`. To react to several event types, write one method for each:

```
from protean import Domain, current_domain
from protean.fields import auto

domain = Domain(name="Bookshop")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


type OrderId = str
type InventoryId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    book_id: str
    quantity: int


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    book_id: str
    quantity: int


class OrderCancelled(Event, part_of="Order"):
    order_id: OrderId
    book_id: str
    quantity: int


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    book_id: str
    quantity: int
    status: str = "PLACED"

    def place(self):
        self.raise_(
            OrderPlaced(
                order_id=self.order_id, book_id=self.book_id, quantity=self.quantity
            )
        )

    def ship(self):
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.order_id, book_id=self.book_id, quantity=self.quantity
            )
        )

    def cancel(self):
        self.status = "CANCELLED"
        self.raise_(
            OrderCancelled(
                order_id=self.order_id, book_id=self.book_id, quantity=self.quantity
            )
        )


class ReduceStock(Command, part_of="Inventory"):
    order_id: OrderId
    book_id: str
    quantity: int


class RestoreStock(Command, part_of="Inventory"):
    order_id: OrderId
    book_id: str
    quantity: int


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: str
    in_stock: int


class ManageInventory(EventHandler, part_of=Order):
    @handle(OrderShipped)
    def reduce_stock(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                book_id=event.book_id,
                quantity=event.quantity,
            )
        )

    @handle(OrderCancelled)
    def restore_stock(self, event: OrderCancelled):
        current_domain.process(
            RestoreStock(
                order_id=event.order_id,
                book_id=event.book_id,
                quantity=event.quantity,
            )
        )
```

Several methods can also handle the same event. Write each one so that it does not depend on the others, because their order is not guaranteed. Put two steps that must run in order in one method. [Methods that handle the same event](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/#sibling-methods) states what happens when one of them fails.

Save data and call an external system in two separate methods. [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md) shows how to split them.

### Handle every event with `$any`

To handle every event on the stream with one method, such as for an audit trail, pass `"$any"` to `@handle`:

```
class AuditEntry(Aggregate):
    event_type: str
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)

    @classmethod
    def from_event(cls, event):
        return cls(event_type=event.__class__.__name__, payload=event.payload)


class OrderAudit(EventHandler, part_of=Order):
    @handle("$any")
    def record(self, event):
        current_domain.repository_for(AuditEntry).add(AuditEntry.from_event(event))
```

When the class also has a method for a specific event, that event goes to its own method only. A second `$any` method in one class makes `domain.init()` raise `IncorrectUsageError`.

## Make the handler safe to run twice

The same event can reach a handler more than once. Check the state before you change it, and return when the change is already there. Set a value where you can, and avoid adding to one. [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md) shows each technique.

## Choose the stream to read

Set `part_of` to the aggregate that raises the events. The handler then reads that aggregate's [stream category](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md).

### Read another stream category

Set `stream_category` to read a stream that several aggregates share. [Explicit Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/#explicit-stream-categories) shows an example.

To change one aggregate when another one raises an event, keep the handler with the aggregate that raises the event, and issue a command. `protean check` reports a handler that reads another aggregate's events as `EVENT_HANDLER_FOREIGN_EVENT`.

### React only to events from one origin stream

Set `source_stream` to handle an event only when a message from that stream category caused it. It applies when the handler reads from the event store:

```
class EmailNotifications(EventHandler, part_of=Order, source_stream="manage_order"):
    @handle(OrderShipped)
    def send_shipping_email(self, event: OrderShipped):
        # Only invoked when OrderShipped was triggered by a command
        # in the manage_order stream, not by a bulk import or replay.
        ...
```

## Set the subscription options

Set `subscription_type`, `subscription_profile` and `subscription_config` to control how the [Protean server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) reads the messages:

```
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 100,
        "enable_dlq": True,
    },
):
    @handle(OrderPlaced)
    def send_confirmation(self, event): ...
```

A stream subscription reads what the [outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md) publishes, so turn the outbox on:

```
domain.config["outbox"]["enabled"] = True
```

[Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md) lists the profiles and the keys of `subscription_config`.

To handle the events that share one value in order, set [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md).

### Send failed messages to a dead letter queue

Set `max_retries` and `enable_dlq` on a stream subscription. Protean moves a message to the dead letter queue after `max_retries` attempts, the first included:

```
class CriticalOrderHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_config={
        "max_retries": 5,
        "enable_dlq": True,
    },
):
    @handle(OrderPlaced)
    def process_order(self, event: OrderPlaced):
        # If this fails 5 times, the message moves to the DLQ
        ...
```

With `enable_dlq` set to `False`, Protean drops the message. A partitioned stream [halts](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering) in both cases.

An event store subscription has no dead letter stream. It records the position of each failed message and retries it later. [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md) shows how to inspect, replay and purge the failed messages of both types.

## Retry transient failures

Set `retries` to run a handler again after an error such as a dropped connection or a timeout. These retries happen inside the handler, before the subscription counts a failed attempt:

```
class InventorySync(EventHandler, part_of=Order, retries=3, backoff="exponential"):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # A ConnectionError here is retried up to 3 times with exponential
        # backoff before the failure surfaces to the subscription.
        ...
```

[Transient retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#transient-retry) states which exceptions Protean retries, what each attempt rolls back, and how to turn the retry on for the whole domain.

## Handle an error

Define a `handle_error` class method. The server calls it with the exception and the message:

```
import logging

logger = logging.getLogger(__name__)


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderShipped)
    def reduce_stock_for_order(self, event):
        # Event handling logic that might raise exceptions
        ...

    @classmethod
    def handle_error(cls, exc: Exception, message):
        """Custom error handling for event processing failures"""
        # Log the error
        event_type = message.metadata.headers.type if message.metadata else None
        logger.error(f"Failed to process event {event_type}: {exc}")

        # Perform recovery operations
        # Example: store failed events for retry, trigger compensating actions, etc.
```

Use `handle_error` to log the failure or to notify someone. [Custom error handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#custom-error-handling) states what happens to the message afterwards.

______________________________________________________________________

See also

**Concept overview:** [Event Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md): How event handlers consume and react to domain events.

**Related guides:**

- [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md): For consuming messages from *external* brokers instead of the internal event store.
- [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md): For maintaining read-optimized projections from domain events.

**Patterns:**

- [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md): Splitting a method that persists from one that calls an external system, and the recipe for syncing several facets of one aggregate from one external snapshot.
- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Ensuring handlers produce correct results even with duplicate delivery.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping handlers thin by delegating to domain logic.
- [Testing Event-Driven Flows](https://docs.proteanhq.com/dev/patterns/testing-event-driven-flows/index.md): Strategies for testing event handlers with pytest.
