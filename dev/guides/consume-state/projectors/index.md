# Projectors

CQRS ES

Projectors are specialized event handlers responsible for maintaining [projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) by listening to domain events and updating projection data accordingly. They apply your domain events to your read models, so each projection reflects the latest changes in your domain.

## How Projectors Work

When an aggregate raises an event, the following sequence occurs:

1. An aggregate raises an event and is persisted. The event is written to the event store.
1. The Protean Engine's subscription detects the new event.
1. The engine matches the event to all projectors subscribed to that stream category.
1. Each matching `@on` handler is invoked within its own Unit of Work.
1. The handler loads or creates the projection record via `current_domain.repository_for()`.
1. Changes to the projection are committed atomically when the UoW completes.

If the handler raises an exception, the UoW rolls back and the event may be retried depending on the subscription configuration.

## Defining a Projector

A projector is a class that subclasses `Projector`. It must be associated with a specific projection via `projector_for`:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import DateTime, Float, Identifier, Integer, String, Text

domain = Domain()

# Process events and commands synchronously for demonstration
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


class Product(Aggregate):
    name: String(max_length=100, required=True)
    description: Text()
    price: Float(required=True)
    stock_quantity: Integer(default=0)

    def adjust_stock(self, quantity):
        self.stock_quantity += quantity
        self.raise_(
            StockAdjusted(
                product_id=self.id,
                quantity=quantity,
                new_stock_quantity=self.stock_quantity,
            )
        )

    @classmethod
    def create(cls, name, description, price, stock_quantity=0):
        product = cls(
            name=name,
            description=description,
            price=price,
            stock_quantity=stock_quantity,
        )
        product.raise_(
            ProductAdded(
                product_id=product.id,
                name=product.name,
                description=product.description,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product


class ProductAdded(Event, part_of=Product):
    product_id: Identifier(required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    stock_quantity: Integer(default=0)


class StockAdjusted(Event, part_of=Product):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    new_stock_quantity: Integer(required=True)


class ProductInventory(Projection):
    """Projection for product inventory data optimized for querying."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    stock_quantity: Integer(default=0)
    last_updated: DateTime()


class ProductCatalog(Projection):
    """Projection for product catalog data optimized for browsing."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    in_stock: String(choices=["YES", "NO"], default="YES")
```

```
class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    """Projector that maintains the ProductInventory projection."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        """Create inventory record when a new product is added."""
        repository = domain.repository_for(ProductInventory)

        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            stock_quantity=event.stock_quantity,
            last_updated=event._metadata.headers.time,
        )

        repository.add(inventory)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        """Update inventory when stock levels change."""
        repository = domain.repository_for(ProductInventory)
        inventory = repository.get(event.product_id)

        inventory.stock_quantity = event.new_stock_quantity
        inventory.last_updated = event._metadata.headers.time

        repository.add(inventory)
```

You must also specify which events to listen to, with either `aggregates` or `stream_categories`. `aggregates` takes a list of aggregate classes and Protean derives the [stream categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) automatically, while `stream_categories` takes a list of stream category names for more fine-grained control. When both are specified, `stream_categories` takes precedence.

Required: `projector_for`

Every projector must specify `projector_for`, the projection class it maintains. Omitting it raises `IncorrectUsageError`.

## Event Handling with `@on`

Projectors use the `@on` decorator (an alias for `@handle`) to specify which events they respond to:

```
class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    """Projector that maintains the ProductInventory projection."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        """Create inventory record when a new product is added."""
        repository = domain.repository_for(ProductInventory)

        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            stock_quantity=event.stock_quantity,
            last_updated=event._metadata.headers.time,
        )

        repository.add(inventory)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        """Update inventory when stock levels change."""
        repository = domain.repository_for(ProductInventory)
        inventory = repository.get(event.product_id)

        inventory.stock_quantity = event.new_stock_quantity
        inventory.last_updated = event._metadata.headers.time

        repository.add(inventory)
```

A single projector can handle multiple events, and multiple projectors can handle the same event:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Identifier, String

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: String(required=True)


class OrderCreated(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_name: String(required=True)


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)
    carrier: String(required=True)


class OrderCancelled(Event, part_of=Order):
    order_id: Identifier(required=True)


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    customer_name: String()
    status: String()


class ShippingReport(Projection):
    order_id: Identifier(identifier=True)
    carrier: String()
```

```
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderCreated)
    def on_order_created(self, event: OrderCreated):
        # Create order summary
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id,
                customer_name=event.customer_name,
                status="CREATED",
            )
        )

    @on(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        # Update shipping status
        self._set_status(event.order_id, "SHIPPED")

    @on(OrderCancelled)
    def on_order_cancelled(self, event: OrderCancelled):
        # Mark as cancelled
        self._set_status(event.order_id, "CANCELLED")

    def _set_status(self, order_id, status):
        repository = current_domain.repository_for(OrderSummary)
        summary = repository.get(order_id)
        summary.status = status
        repository.add(summary)


class ShippingReportProjector(
    Projector,
    projector_for=ShippingReport,
    aggregates=[Order],
):
    @on(OrderShipped)  # Same event, different projector
    def on_order_shipped(self, event: OrderShipped):
        # Update shipping metrics
        current_domain.repository_for(ShippingReport).add(
            ShippingReport(order_id=event.order_id, carrier=event.carrier)
        )
```

## Cross-Aggregate Projections

Projectors can listen to events from multiple aggregates to create comprehensive views:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Float, Identifier, Integer, String

domain = Domain(name="Shop")


class Customer(Aggregate):
    name: String(required=True)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)


class Payment(Aggregate):
    customer_id: Identifier(required=True)
    amount: Float(required=True)


class Inventory(Aggregate):
    sku: String(required=True)


class CustomerRegistered(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    name: String(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Float(required=True)


class PaymentProcessed(Event, part_of=Payment):
    payment_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    amount: Float(required=True)


class CustomerOrderSummary(Projection):
    customer_id: Identifier(identifier=True)
    name: String()
    order_count: Integer(default=0)
    order_total: Float(default=0.0)
    amount_paid: Float(default=0.0)


class SystemMetrics(Projection):
    name: String(identifier=True)
    customers: Integer(default=0)
    orders: Integer(default=0)
```

```
class CustomerOrderSummaryProjector(
    Projector,
    projector_for=CustomerOrderSummary,
    aggregates=[Customer, Order, Payment],
):
    @on(CustomerRegistered)
    def on_customer_registered(self, event: CustomerRegistered):
        # Initialize customer summary
        current_domain.repository_for(CustomerOrderSummary).add(
            CustomerOrderSummary(customer_id=event.customer_id, name=event.name)
        )

    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Update order count and total
        repository = current_domain.repository_for(CustomerOrderSummary)
        summary = repository.get(event.customer_id)
        summary.order_count += 1
        summary.order_total += event.total
        repository.add(summary)

    @on(PaymentProcessed)
    def on_payment_processed(self, event: PaymentProcessed):
        # Update payment status
        repository = current_domain.repository_for(CustomerOrderSummary)
        summary = repository.get(event.customer_id)
        summary.amount_paid += event.amount
        repository.add(summary)
```

For more granular control, use [stream categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) instead of aggregates. A stream category is qualified with the domain name (`<domain>::<aggregate>`). Protean adds the domain prefix to a value without `::`, so `"order"` registers as `<domain>::order`. Read the category from the registered aggregate's `meta_.stream_category`, so it stays correct when the aggregate sets its own category:

```
class SystemMetricsProjector(
    Projector,
    projector_for=SystemMetrics,
    stream_categories=[
        Customer.meta_.stream_category,  # "<domain>::customer"
        Order.meta_.stream_category,  # "<domain>::order"
        Payment.meta_.stream_category,  # "<domain>::payment"
        Inventory.meta_.stream_category,  # "<domain>::inventory"
    ],
):
    @on(CustomerRegistered)
    def on_customer_registered(self, event: CustomerRegistered):
        # Update customer metrics
        metrics = self._metrics()
        metrics.customers += 1
        current_domain.repository_for(SystemMetrics).add(metrics)

    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Update order metrics
        metrics = self._metrics()
        metrics.orders += 1
        current_domain.repository_for(SystemMetrics).add(metrics)

    def _metrics(self):
        repository = current_domain.repository_for(SystemMetrics)
        return repository.get_or_none("all") or SystemMetrics(name="all")
```

## Idempotency

Projectors should be idempotent to handle duplicate events gracefully:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Identifier, String

domain = Domain(name="Accounts")


class User(Aggregate):
    email: String(required=True)
    name: String(required=True)


class UserRegistered(Event, part_of=User):
    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


class UserProfile(Projection):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()
```

```
from protean import current_domain
from protean.exceptions import ObjectNotFoundError


class UserProfileProjector(Projector, projector_for=UserProfile, aggregates=[User]):
    @on(UserRegistered)
    def on_user_registered(self, event: UserRegistered):
        repository = current_domain.repository_for(UserProfile)

        # Check if profile already exists
        try:
            repository.get(event.user_id)
            # Profile already exists, skip creation
            return
        except ObjectNotFoundError:
            pass  # Expected case - create new profile

        profile = UserProfile(user_id=event.user_id, email=event.email, name=event.name)
        repository.add(profile)
```

### At-least-once delivery

Event delivery to projectors is at-least-once: after a publish-then-crash the outbox republishes the message, and a broker can redeliver a message whose read-model write already committed but was not yet acknowledged. The same event therefore reaches a projector more than once, carrying the same `_metadata.headers.id` each time. A projector that accumulates (`total_reviews += 1`) will double-count unless it is made idempotent.

The safest design is an idempotent upsert, as above: recompute or set the value rather than increment it, so re-applying the same event is harmless.

### Opting into built-in deduplication

When a projector genuinely cannot be expressed as an upsert, opt into framework-managed deduplication with `idempotent=True`:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Identifier, Integer, String

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: String(required=True)


class ReviewApproved(Event, part_of=Product):
    review_id: Identifier(required=True)
    product_id: Identifier(required=True)


class ProductStats(Projection):
    product_id: Identifier(identifier=True)
    total_reviews: Integer(default=0)
```

```
class RatingProjector(
    Projector,
    projector_for=ProductStats,
    aggregates=[Product],
    idempotent=True,
):
    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved):
        repository = current_domain.repository_for(ProductStats)
        stats = repository.get(event.product_id)
        stats.total_reviews += 1  # applied exactly once per event
        repository.add(stats)
```

Each handler method records a `(message_id, handler)` marker in the same transaction as its read-model write, so a redelivered event is skipped. This is atomic (exactly-once) only when the projection is backed by a transactional provider, since the marker and the read model then share one transaction. For a cache-backed projection the option has no effect and you must write an idempotent upsert instead. The marker table is created only for domains that use the option; run `protean db setup` to create it. See [ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md) for the design and its boundaries.

A handler method that publishes to a broker has its messages sent after the commit. Protean stores those messages on the marker, in the same transaction, and clears them once they are sent. A send can fail, or the process can stop before the send. The redelivery then sends the stored messages and skips the handler method. Delivery of these messages is at least once. The stored messages go out only on a redelivery, and [Exactly-once effect](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect) lists the cases that end the redeliveries. A [projection rebuild](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) deletes the projector's markers with the messages they hold.

Keep three boundaries in mind:

- **Use a relational projection in production**: The exactly-once and concurrency guarantees rely on a transactional provider that materializes the marker's unique index. The in-memory provider enforces neither, so there the option only skips ordinary sequential redeliveries.
- **Adding the option to an existing deployment needs a schema change**: The marker table appears only once a projector or a subscriber sets `idempotent=True`; run `protean db setup` (or, on a database under [schema migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md), `protean db migrate` and `protean db upgrade`) before deploying, or the first delivery fails querying a missing table.
- **Markers accumulate**: One row is written per `(message_id, handler)`. Prune markers older than your redelivery/recovery window by running `protean idempotency cleanup` periodically (from cron). The retention window and batch size come from `[consume_idempotency.cleanup]` (default 7 days / 5000 rows). Renaming a projector method changes its `handler` identity, orphaning its old markers, which the same cleanup eventually removes.

## Transient-failure retries

A projector can retry a handler method *in place* when it fails with a transient exception, before the message is ever re-delivered or routed to the DLQ. Set `retries` (and optionally `backoff` / `retry_exceptions`) on the projector, exactly as on [event handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#transient-failure-retries):

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Identifier, Integer, String

domain = Domain(name="Warehouse")


class InventoryItem(Aggregate):
    sku: String(required=True)
    quantity: Integer(default=0)


class StockDepleted(Event, part_of=InventoryItem):
    item_id: Identifier(required=True)
    sku: String(required=True)


class LowStockReport(Projection):
    item_id: Identifier(identifier=True)
    sku: String()
    status: String()
```

```
class LowStockReportProjector(
    Projector,
    projector_for=LowStockReport,
    aggregates=[InventoryItem],
    retries=8,
    backoff="exponential",
    retry_exceptions=["protean.exceptions.TransactionError"],
):
    @on(StockDepleted)
    def on_stock_depleted(self, event: StockDepleted):
        repository = current_domain.repository_for(LowStockReport)
        report = repository.get_or_none(event.item_id) or LowStockReport(
            item_id=event.item_id, sku=event.sku
        )
        report.status = "OUT_OF_STOCK"
        repository.add(report)
```

Each attempt runs in a fresh Unit of Work, so a partial read-model write from a failed attempt is rolled back before the next one begins. This retry is the natural fix for a concurrency race in which a level-triggered event is delivered twice and both runs take the create path for the same read-model key. The losing run hits a primary-key conflict (a `TransactionError`, which the version/OCC retry does *not* cover). Adding `TransactionError` to `retry_exceptions` lets the losing run retry instead of aborting the command under `event_processing=sync`.

The retry re-runs the *same* handler, so the runs converge automatically only if the handler re-checks existence each time. Write the handler as an idempotent upsert (get-or-create, as under [Idempotency](#idempotency) above) instead of an unconditional `repo.add(...)`. On the retry the winning run's record is now visible, so the handler takes the update path and commits cleanly.

The behaviour is identical to event and command handlers: it is opt-in and disabled unless `retries` is set or `server.transient_retry` is enabled. See [`server.transient_retry`](https://docs.proteanhq.com/dev/reference/configuration/index.md) for domain-wide defaults.

## Event Ordering

Be aware that events may not always arrive in the expected order. Design projectors to handle out-of-order events:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import DateTime, Identifier, String

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: String(required=True)


class OrderCreated(Event, part_of=Order):
    order_id: Identifier(required=True)


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)


class OrderStatus(Projection):
    order_id: Identifier(identifier=True)
    status: String()
    last_updated: DateTime()
```

```
class OrderStatusProjector(Projector, projector_for=OrderStatus, aggregates=[Order]):
    @on(OrderCreated)
    def on_order_created(self, event: OrderCreated):
        repository = current_domain.repository_for(OrderStatus)

        # Use event timestamp to handle ordering
        status = OrderStatus(
            order_id=event.order_id,
            status="CREATED",
            last_updated=event._metadata.headers.time,
        )
        repository.add(status)

    @on(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repository = current_domain.repository_for(OrderStatus)
        status = repository.get(event.order_id)

        # Only update if this event is newer
        if event._metadata.headers.time > status.last_updated:
            status.status = "SHIPPED"
            status.last_updated = event._metadata.headers.time
            repository.add(status)
```

When two events about the same entity must never be applied at the same time, set `sequential_by` to a field every handled event carries, such as `sequential_by="product_id"`. On a broker that supports partitioning and a stream subscription, events in the same stream category that share a value are then processed one at a time and in publish order. Events from different categories are not ordered against each other, so a projector over two aggregates can still apply a `Customer` event and an `Order` event for the same customer at the same time. See [Sequential processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md).

## Error Handling

A projector should catch the errors it expects, such as `ObjectNotFoundError`, and log and re-raise any other error:

The elements this example uses

```
import logging

from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.exceptions import ObjectNotFoundError
from protean.fields import Float, Identifier, Integer, String

logger = logging.getLogger(__name__)

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: String(required=True)
    price: Float(required=True)


class ProductAdded(Event, part_of=Product):
    product_id: Identifier(required=True)
    name: String(required=True)
    price: Float(required=True)
    stock_quantity: Integer(default=0)


class ProductInventory(Projection):
    product_id: Identifier(identifier=True)
    name: String(max_length=50)
    price: Float()
    stock_quantity: Integer(default=0)
```

```
class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        try:
            repository = current_domain.repository_for(ProductInventory)

            # Check if inventory already exists
            try:
                repository.get(event.product_id)
                # Handle duplicate case
                return
            except ObjectNotFoundError:
                pass  # Expected case - create new inventory

            inventory = ProductInventory(
                product_id=event.product_id,
                name=event.name,
                price=event.price,
                stock_quantity=event.stock_quantity,
            )

            repository.add(inventory)

        except Exception as e:
            # Log error and potentially raise for retry mechanisms
            logger.error(f"Failed to process ProductAdded event: {e}")
            raise
```

## Handling Deletions

When a projection record should be removed in response to an event, filter the repository's query for it and call `delete()`. `delete()` returns the number of records it removed:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Identifier, String

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: String(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_name: String(required=True)


class OrderDelivered(Event, part_of=Order):
    order_id: Identifier(required=True)


class ActiveOrder(Projection):
    order_id: Identifier(identifier=True)
    customer_name: String()
    status: String()
```

```
class ActiveOrderProjector(Projector, projector_for=ActiveOrder, aggregates=[Order]):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repository = current_domain.repository_for(ActiveOrder)
        repository.add(
            ActiveOrder(
                order_id=event.order_id,
                customer_name=event.customer_name,
                status="placed",
            )
        )

    @on(OrderDelivered)
    def on_order_delivered(self, event: OrderDelivered):
        repository = current_domain.repository_for(ActiveOrder)
        repository.query.filter(order_id=event.order_id).delete()
```

`delete()` removes only the records the query returns, and a query returns at most the projection's `limit` (100 by default). When a filter can match more records than that, call `.limit(None)` before `delete()`.

## Complete Example

In the example below, two projectors maintain two read models from a single aggregate:

```
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import DateTime, Float, Identifier, Integer, String, Text

domain = Domain()

# Process events and commands synchronously for demonstration
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


class Product(Aggregate):
    name: String(max_length=100, required=True)
    description: Text()
    price: Float(required=True)
    stock_quantity: Integer(default=0)

    def adjust_stock(self, quantity):
        self.stock_quantity += quantity
        self.raise_(
            StockAdjusted(
                product_id=self.id,
                quantity=quantity,
                new_stock_quantity=self.stock_quantity,
            )
        )

    @classmethod
    def create(cls, name, description, price, stock_quantity=0):
        product = cls(
            name=name,
            description=description,
            price=price,
            stock_quantity=stock_quantity,
        )
        product.raise_(
            ProductAdded(
                product_id=product.id,
                name=product.name,
                description=product.description,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product


class ProductAdded(Event, part_of=Product):
    product_id: Identifier(required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    stock_quantity: Integer(default=0)


class StockAdjusted(Event, part_of=Product):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    new_stock_quantity: Integer(required=True)


class ProductInventory(Projection):
    """Projection for product inventory data optimized for querying."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    stock_quantity: Integer(default=0)
    last_updated: DateTime()


class ProductCatalog(Projection):
    """Projection for product catalog data optimized for browsing."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    description: Text(required=True)
    price: Float(required=True)
    in_stock: String(choices=["YES", "NO"], default="YES")


class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    """Projector that maintains the ProductInventory projection."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        """Create inventory record when a new product is added."""
        repository = domain.repository_for(ProductInventory)

        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            stock_quantity=event.stock_quantity,
            last_updated=event._metadata.headers.time,
        )

        repository.add(inventory)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        """Update inventory when stock levels change."""
        repository = domain.repository_for(ProductInventory)
        inventory = repository.get(event.product_id)

        inventory.stock_quantity = event.new_stock_quantity
        inventory.last_updated = event._metadata.headers.time

        repository.add(inventory)


class ProductCatalogProjector(
    Projector,
    projector_for=ProductCatalog,
    aggregates=[Product],
):
    """Projector that maintains the ProductCatalog projection."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        """Create catalog entry when a new product is added."""
        repository = domain.repository_for(ProductCatalog)

        catalog_entry = ProductCatalog(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            in_stock="YES" if event.stock_quantity > 0 else "NO",
        )

        repository.add(catalog_entry)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        """Update catalog availability when stock changes."""
        repository = domain.repository_for(ProductCatalog)
        catalog_entry = repository.get(event.product_id)

        catalog_entry.in_stock = "YES" if event.new_stock_quantity > 0 else "NO"

        repository.add(catalog_entry)


# Initialize the domain
domain.init()

# Demonstrate the projector workflow
if __name__ == "__main__":
    with domain.domain_context():
        # Create a new product
        product = Product.create(
            name="Laptop",
            description="High-performance laptop",
            price=999.99,
            stock_quantity=50,
        )

        # Persist the product (this will trigger ProductAdded event)
        product_repo = domain.repository_for(Product)
        product_repo.add(product)

        # Verify projections were updated
        inventory_repo = domain.repository_for(ProductInventory)
        catalog_repo = domain.repository_for(ProductCatalog)

        inventory = inventory_repo.get(product.id)
        catalog = catalog_repo.get(product.id)

        print("=== After Product Creation ===")
        print(f"Product: {product.name} (Stock: {product.stock_quantity})")
        print(
            f"Inventory Projection: {inventory.name} (Stock: {inventory.stock_quantity})"
        )
        print(f"Catalog Projection: {catalog.name} (In Stock: {catalog.in_stock})")

        # Adjust stock (this will trigger StockAdjusted event)
        product.adjust_stock(-30)  # Sell 30 units
        product_repo.add(product)

        # Verify projections were updated again
        inventory = inventory_repo.get(product.id)
        catalog = catalog_repo.get(product.id)

        print("\n=== After Stock Adjustment ===")
        print(f"Product: {product.name} (Stock: {product.stock_quantity})")
        print(
            f"Inventory Projection: {inventory.name} (Stock: {inventory.stock_quantity})"
        )
        print(f"Catalog Projection: {catalog.name} (In Stock: {catalog.in_stock})")

        # Sell all remaining stock
        product.adjust_stock(-20)  # Sell remaining 20 units
        product_repo.add(product)

        # Verify out-of-stock status
        inventory = inventory_repo.get(product.id)
        catalog = catalog_repo.get(product.id)

        print("\n=== After Selling All Stock ===")
        print(f"Product: {product.name} (Stock: {product.stock_quantity})")
        print(
            f"Inventory Projection: {inventory.name} (Stock: {inventory.stock_quantity})"
        )
        print(f"Catalog Projection: {catalog.name} (In Stock: {catalog.in_stock})")

        # Assertions for testing
        assert inventory.stock_quantity == 0
        assert catalog.in_stock == "NO"
        print("\n✅ All projections updated correctly!")
```

This example demonstrates:

- **Multiple Projections**: `ProductInventory` for detailed inventory tracking and `ProductCatalog` for simplified browsing
- **Multiple Projectors**: Each projection has its own dedicated projector
- **Event Handling**: Both projectors respond to the same events but update different projections
- **Real-time Updates**: Projections are automatically updated when domain events occur

## Testing Projectors

### Unit Testing

Test individual projector methods by creating events and calling the methods directly:

```
import pytest


@pytest.fixture
def test_domain():
    domain.init()
    with domain.domain_context():
        yield domain


def test_product_inventory_projector_on_product_added(test_domain):
    # Create test event
    event = ProductAdded(
        product_id="test-123",
        name="Test Product",
        description="A test product",
        price=99.99,
        stock_quantity=10,
    )

    # Create projector instance
    projector = ProductInventoryProjector()

    # Call the handler method
    projector.on_product_added(event)

    # Verify projection was created
    repository = test_domain.repository_for(ProductInventory)
    inventory = repository.get("test-123")

    assert inventory.name == "Test Product"
    assert inventory.stock_quantity == 10
```

### Integration Testing

Test the complete flow by raising events from aggregates:

```
def test_projector_integration(test_domain):
    # Create and persist aggregate
    product = Product.create(
        name="Integration Test Product",
        description="Testing projector integration",
        price=149.99,
        stock_quantity=25,
    )

    product_repo = test_domain.repository_for(Product)
    product_repo.add(product)  # This triggers events

    # Verify projections were updated via view_for (read-only)
    inventory_view = test_domain.view_for(ProductInventory)
    catalog_view = test_domain.view_for(ProductCatalog)

    inventory = inventory_view.get(product.id)
    catalog = catalog_view.get(product.id)

    assert inventory.name == "Integration Test Product"
    assert catalog.in_stock == "YES"
```

______________________________________________________________________

See also

**Concept overviews:**

- [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): Read-optimized views in CQRS.
- [Projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md): Specialized handlers that maintain projections.

**Patterns:**

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Structuring events so projectors can build reliable read models.
- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Ensuring projectors handle replayed events correctly.
