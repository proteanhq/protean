# Stream Categories

Applies to: DDD · CQRS · Event Sourcing

Stream categories are a fundamental concept in Protean that organize and route messages (events and commands) throughout your application. Message subscriptions, event sourcing, and cross-aggregate coordination all depend on stream categories.

## What is a Stream Category?

A stream category is a logical name that groups related messages together. When an aggregate raises events or processes commands, these messages are organized by their stream category, enabling handlers to subscribe to specific message streams.

Think of stream categories as "channels" or "topics" through which aggregates communicate with the rest of your system. All events raised by an aggregate and all commands targeting it are organized under its stream category.

## How Stream Categories Work

### Message Organization

Messages in Protean are organized in streams with a hierarchical naming structure:

```
<domain>::<stream_category>-<aggregate_id>
```

For example:

- `ecommerce::order-123`: All messages for Order with ID 123
- `ecommerce::user-456`: All messages for User with ID 456
- `inventory::product-789`: All messages for Product with ID 789

This structure ensures that:

1. All messages for a specific aggregate instance are grouped together
1. Messages can be easily traced to their source aggregate
1. Event sourcing can reconstruct aggregate state from its message stream
1. Messages maintain ordering guarantees within a stream

### Domain-Scoped Categories

Internally, Protean prefixes stream categories with the domain name to create fully qualified stream categories. This ensures uniqueness across different domains in multi-domain applications:

```
# Your aggregate definition
class Order(Aggregate): ...


# Internally becomes: "ecommerce::order"
# Where "ecommerce" is your domain name
```

## Defining Stream Categories

### Aggregates

Stream categories are primarily defined at the aggregate level. By default, the stream category is automatically derived as the snake_case version of the aggregate's class name:

```
class User(Aggregate): ...


# Stream category: "ecommerce::user"


class OrderItem(Aggregate): ...


# Stream category: "ecommerce::order_item"
```

You can explicitly specify a stream category:

```
class Order(Aggregate, stream_category="customer_orders"): ...


# Stream category: "ecommerce::customer_orders"
```

Learn more in the [Aggregates configuration](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/#stream_category) section.

### Events

Events inherit their stream category from their associated aggregate. The event's metadata includes a `stream` field that contains the full stream name:

```
{
    "stream": "ecommerce::order-123",
    "type": "ecommerce.OrderPlaced.v1",
    ...
}
```

This stream name is automatically constructed from the aggregate's stream category and identity.

Learn more in the [Events metadata](https://docs.proteanhq.com/dev/guides/domain-definition/events/#stream-category) section.

### Commands

Commands are routed by their target aggregate's stream category too. They go to a separate command stream, `<stream_category>:command`, so a command for `Order` is stored in `ecommerce::order:command-<id>`:

```
class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(required=True)
    # Routes to Order's command stream ("ecommerce::order:command")
```

## Stream Categories in Handlers

Handlers (event handlers, command handlers, and projectors) use stream categories to determine which message streams they subscribe to. Event handlers and projectors read the aggregate's stream category. Command handlers read its command stream, `<stream_category>:command`, as shown above.

### Default Behavior

An event handler subscribes to its aggregate's stream category by default:

```
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)


handled_orders = []


class OrderEventHandler(EventHandler, part_of=Order):
    # Subscribes to Order's stream category ("ecommerce::order")

    @handle(OrderPlaced)
    def handle_order_placed(self, event):
        handled_orders.append(event.order_id)
```

### Explicit Stream Categories

Handlers can explicitly specify which stream category to subscribe to:

```
report = []


class OrderReportHandler(EventHandler, part_of=Order, stream_category="all_orders"):
    # Subscribes to "ecommerce::all_orders" instead of Order's default

    @handle("$any")
    def record(self, event):
        report.append(event.to_dict())
```

This allows multiple aggregates to publish to shared stream categories for specific use cases. A handler like this one reads every event on the shared stream with `@handle("$any")`, for a report or an audit log, and leaves every aggregate as it is.

Protean prefixes a handler's category with the domain name when the category has no `::`. In the `ecommerce` domain, `all_orders` registers as `ecommerce::all_orders`, which is where an aggregate with `stream_category="all_orders"` writes its events. `$all` and a value that already contains `::` stay as written. A projector's `stream_categories` follow the same rule. An aggregate's category is prefixed even when it contains `::`, so a handler that reads an aggregate with `stream_category="billing::invoice"` names `ecommerce::billing::invoice`, or uses `part_of`. Subscribers are not affected: they read broker streams by the name you give them.

### Changing Another Aggregate

When an event on one aggregate's stream must change another aggregate, the handler stays with the aggregate that owns the event. It issues a command, and the other aggregate's command handler does the write. Take an `Order` that raises `OrderShipped`, and an `Inventory` that changes through a `ReduceStock` command:

```
class Order(Aggregate):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)

    def ship(self):
        self.raise_(
            OrderShipped(
                order_id=self.id,
                product_id=self.product_id,
                quantity=self.quantity,
            )
        )


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


class Inventory(Aggregate):
    product_id: Identifier(identifier=True)
    in_stock: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id, quantity):
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class ReduceStock(Command, part_of=Inventory):
    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
```

The event handler on `Order` issues the command, and Inventory's command handler applies it:

```
class OrderEventHandler(EventHandler, part_of=Order):
    """Asks Inventory to reduce stock when an order ships."""

    @handle(OrderShipped)
    def reduce_stock(self, event):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReduceStock)
    def reduce_stock(self, command):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)

        # Events arrive at least once. Skip an order already applied.
        if command.order_id in inventory.applied_order_ids:
            return

        inventory.reduce_stock(command.order_id, command.quantity)
        repo.add(inventory)
```

In this example:

- The event handler is part of `Order` and reads the `order` stream category, where `OrderShipped` is raised.
- `ReduceStock` is part of `Inventory`, so it is routed to Inventory's command handler. `Inventory` changes only through that handler.

Do not make an event handler part of the aggregate it changes when the events it handles belong to another aggregate. `protean check` reports `EVENT_HANDLER_FOREIGN_EVENT` when a handler handles an event that a single other aggregate in the same domain defines. The [event handlers guide](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#defining-an-event-handler) has a full, runnable version of this hand-off.

Learn more:

- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#configuration-options)
- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/#stream-category)
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)

## Stream Categories in Subscriptions

The Protean [Server/Engine](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md) uses stream categories to create subscriptions that poll for new messages and deliver them to handlers.

### Subscription Creation

When the engine starts, it:

1. Identifies all handlers (event handlers, command handlers, projectors)
1. Infers or reads their stream category
1. Creates a subscription for each event handler and projector on its stream category, and one subscription per command stream category, which hands each command to the handler registered for it
1. Begins polling for messages

```
# fragment
# Example: How the engine creates subscriptions
handler_cls = OrderEventHandler
stream_category = "ecommerce::order"  # Inferred from handler

subscription = engine.subscription_factory.create_subscription(
    handler=handler_cls,
    stream_category=stream_category,
)
```

### Multiple Handlers, Same Stream

Multiple handlers can subscribe to the same stream category. Each handler gets its own subscription with independent position tracking:

```
notified = []
counted = []


class OrderNotificationHandler(EventHandler, part_of=Order):
    # Subscription 1 to the "ecommerce::order" stream

    @handle(OrderPlaced)
    def notify(self, event):
        notified.append(event.order_id)


class OrderAnalyticsHandler(EventHandler, part_of=Order):
    # Subscription 2 to the "ecommerce::order" stream

    @handle(OrderPlaced)
    def count(self, event):
        counted.append(event.order_id)
```

Both handlers receive all events from the `order` stream category, but process them independently at their own pace.

Learn more in [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/#stream-categories).

## Stream Categories and Event Sourcing

For event-sourced aggregates (marked with `event_sourced=True`), stream categories become even more critical:

```
class Account(Aggregate, event_sourced=True):
    account_number: String(required=True)
    balance: Float(default=0.0)
```

In event-sourced aggregates:

1. **All state changes** are captured as events in the aggregate's stream
1. **Aggregate state** is reconstructed by replaying events from its stream
1. **No traditional database** is needed to store aggregate state
1. **Complete audit trail** is maintained in the event stream

The stream for an event-sourced aggregate instance (e.g., `ecommerce::account-123`) contains the complete history of that aggregate's state changes.

## Fact Events and Stream Categories

When aggregates are configured with `fact_events=True`, Protean generates special fact events that use a modified stream category:

```
class User(Aggregate, fact_events=True): ...


# Regular events: ecommerce::user-123
# Fact events: ecommerce::user-fact-123
```

Fact event streams use the pattern `<stream_category>-fact-<aggregate_id>`, allowing separate subscription management for fact events versus delta events.

Learn more in [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events).

## Best Practices

### 1. Use Descriptive Names

Choose stream categories that clearly indicate the aggregate's purpose and align with your domain language:

```
# Good
class Order(Aggregate, stream_category="customer_order"): ...


# Less clear
class Order(Aggregate, stream_category="ord"): ...
```

### 2. Be Consistent

Use a consistent naming convention across your domain:

```
# Consistent: all use snake_case
stream_category = "customer_order"
stream_category = "order_item"
stream_category = "order_shipment"

# Inconsistent: mixed styles
stream_category = "customerOrder"
stream_category = "order-item"
stream_category = "OrderShipment"
```

### 3. Consider Logical Grouping

Related aggregates can share prefixes to indicate their relationship:

```
class Order(Aggregate, stream_category="order"): ...


class OrderItem(Aggregate, stream_category="order_item"): ...


class Shipment(Aggregate, stream_category="order_shipment"): ...
```

### 4. Override When Necessary

Use explicit stream categories when the default doesn't align with your domain language:

```
# Default would be "purchase_order"
class PurchaseOrder(Aggregate, stream_category="order"): ...
```

### 5. Change Another Aggregate Through a Command

By default, a handler subscribes to the stream of the aggregate it is part of. When an event must change a different aggregate, the handler issues a command to that aggregate, as shown in [Changing Another Aggregate](#changing-another-aggregate). Each aggregate then changes only through its own command handler.

### 6. Avoid Generic Names

Don't use overly generic stream categories that make it unclear what messages they contain:

```
# fragment
# Avoid
class Data(Aggregate, stream_category="data"): ...
class Entity(Aggregate, stream_category="entity"): ...
class Items(Aggregate, stream_category="items"): ...

# Better
class Product(Aggregate, stream_category="product"): ...
class Customer(Aggregate, stream_category="customer"): ...
class Order(Aggregate, stream_category="order"): ...
```

## Common Patterns

### Pattern 1: Single Aggregate, Single Handler

The simplest pattern - one aggregate, one handler:

```
class Order(Aggregate): ...


class OrderEventHandler(EventHandler, part_of=Order):
    # Subscribes to Order's stream category
    ...
```

### Pattern 2: Single Aggregate, Multiple Handlers

Multiple handlers processing events from the same aggregate:

```
class Order(Aggregate): ...


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)


class OrderNotificationHandler(EventHandler, part_of=Order): ...


class OrderAnalyticsHandler(EventHandler, part_of=Order): ...


class OrderSummaryProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order]
): ...
```

Each handler subscribes to the `order` stream category independently.

### Pattern 3: Cross-Aggregate Event Propagation

One aggregate reacting to another's events. The event handler stays with `Order` and issues a command that `Inventory` handles:

```
class Order(Aggregate): ...


class Inventory(Aggregate): ...


class OrderEventHandler(EventHandler, part_of=Order):
    """Issues ReduceStock to Inventory when an order ships."""


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Applies ReduceStock to Inventory and skips an order already applied."""
```

### Pattern 4: Multi-Aggregate Projections

Projections built from multiple aggregate streams:

```
class Customer(Aggregate): ...


class Product(Aggregate): ...


class SalesDashboard(Projection):
    dashboard_id: Identifier(identifier=True)


class SalesDashboardProjector(
    Projector,
    projector_for=SalesDashboard,
    stream_categories=[
        Order.meta_.stream_category,  # "<domain>::order"
        Customer.meta_.stream_category,  # "<domain>::customer"
        Product.meta_.stream_category,  # "<domain>::product"
    ],
):
    """Builds comprehensive sales view from multiple sources."""
```
