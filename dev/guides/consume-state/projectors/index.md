# Projectors

CQRS ES

Here is how to write the class that fills a [projection](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) from events. To learn how events reach a projector, and how it differs from an event handler, see [Projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md).

## Define a projector

Subclass `Projector`, and name the projection in `projector_for`. Name the aggregates that raise the events in `aggregates`:

The elements this example uses

```
import datetime

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import auto, field

domain = Domain()

# Process events and commands synchronously for demonstration
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


type ProductId = str


class Product(Aggregate):
    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0

    def adjust_stock(self, quantity):
        self.stock_quantity += quantity
        self.raise_(
            StockAdjusted(
                product_id=self.product_id,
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
                product_id=product.product_id,
                name=product.name,
                description=product.description,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product


class ProductAdded(Event, part_of=Product):
    product_id: ProductId
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0


class StockAdjusted(Event, part_of=Product):
    product_id: ProductId
    quantity: int
    new_stock_quantity: int


class ProductInventory(Projection):
    """Projection for product inventory data optimized for querying."""

    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0
    last_updated: datetime.datetime | None = None


class ProductCatalog(Projection):
    """Projection for product catalog data optimized for browsing."""

    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    in_stock: str = field(choices=["YES", "NO"], default="YES")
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

Write one method for each event, and decorate it with `@on`. In the method, load or create the record, and save it with `add()`. For a projection in a cache, [write through the cache](https://docs.proteanhq.com/dev/guides/consume-state/projections/#write-a-record).

The Projector reference lists every class keyword.

## Fill two projections from one event

Write one projector for each projection. Each one can handle the same event:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: str


class OrderCreated(Event, part_of=Order):
    order_id: str
    customer_name: str


class OrderShipped(Event, part_of=Order):
    order_id: str
    carrier: str


class OrderCancelled(Event, part_of=Order):
    order_id: str


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None


class ShippingReport(Projection):
    order_id: str = auto(identifier=True)
    carrier: str | None = None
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

## Read events from several aggregates

List every aggregate in `aggregates`:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto, field

domain = Domain(name="Shop")


class Customer(Aggregate):
    name: str


class Order(Aggregate):
    customer_id: str
    total: float


class Payment(Aggregate):
    customer_id: str
    amount: float


class Inventory(Aggregate):
    sku: str


class CustomerRegistered(Event, part_of=Customer):
    customer_id: str
    name: str


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str
    total: float


class PaymentProcessed(Event, part_of=Payment):
    payment_id: str
    customer_id: str
    amount: float


class CustomerOrderSummary(Projection):
    customer_id: str = auto(identifier=True)
    name: str | None = None
    order_count: int = 0
    order_total: float = 0.0
    amount_paid: float = 0.0


class SystemMetrics(Projection):
    name: str = field(identifier=True, max_length=50)
    customers: int = 0
    orders: int = 0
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

To name the streams instead, set `stream_categories`. Take each name from `meta_.stream_category`, so that it stays correct when an aggregate sets its own category:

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

When you set both, `stream_categories` replaces the streams of `aggregates`.

## Make the projector safe to run twice

The same event can reach a projector more than once. Look for the record before you create it, and set each value to what the event states:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Accounts")


class User(Aggregate):
    email: str
    name: str


class UserRegistered(Event, part_of=User):
    user_id: str
    email: str
    name: str


class UserProfile(Projection):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None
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

### Skip an event that was already applied

When a method must add to a value, set `idempotent=True`. Protean then records each event that a method applied, and skips the event when it arrives again:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: str


class ReviewApproved(Event, part_of=Product):
    review_id: str
    product_id: str


class ProductStats(Projection):
    product_id: str = auto(identifier=True)
    total_reviews: int = 0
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

1. Store the projection in a relational database. The option has no effect on a projection in a cache.
1. Create the table that holds the records. Run `protean db setup`, or `protean db migrate` and `protean db upgrade` on a database under [schema migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md). Do this before you deploy the projector, because the first event fails without the table.
1. Run [`protean idempotency cleanup`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md) on a schedule to delete old records.

[Exactly-once effect](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect) states what the option covers on each database, and what happens to messages that the method publishes.

## Retry transient failures

Set `retries` to run a method again after a transient error. Two runs that create the same record at the same time need one more setting. The second run fails with `TransactionError`, and the retry of version conflicts does not cover that exception. Name it in `retry_exceptions`:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Warehouse")


class InventoryItem(Aggregate):
    sku: str
    quantity: int = 0


class StockDepleted(Event, part_of=InventoryItem):
    item_id: str
    sku: str


class LowStockReport(Projection):
    item_id: str = auto(identifier=True)
    sku: str | None = None
    status: str | None = None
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

`retry_exceptions` replaces the configured exceptions, so this projector retries `TransactionError` only. To retry a dropped connection or a timeout too, add `"builtins.ConnectionError"` and `"builtins.TimeoutError"` to the list.

The method must look for the record each time it runs, as this one does with `get_or_none()`. The second run then finds the record and updates it. [Look for the record before you create it](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/#concurrent-creates) explains this conflict.

[Transient retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#transient-retry) states which exceptions Protean retries, what each attempt rolls back, and how to turn the retry on for the whole domain.

## Handle events that arrive out of order

Save the time of the last event on the projection, and skip an event unless it is newer. Skip a repeated `OrderCreated` when the record exists:

The elements this example uses

```
import datetime

from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: str


class OrderCreated(Event, part_of=Order):
    order_id: str


class OrderShipped(Event, part_of=Order):
    order_id: str


class OrderStatus(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = None
    last_updated: datetime.datetime | None = None
```

```
class OrderStatusProjector(Projector, projector_for=OrderStatus, aggregates=[Order]):
    @on(OrderCreated)
    def on_order_created(self, event: OrderCreated):
        repository = current_domain.repository_for(OrderStatus)

        # The same event can arrive twice
        if repository.get_or_none(event.order_id):
            return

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

When `OrderShipped` arrives before `OrderCreated`, `get()` raises `ObjectNotFoundError`. The subscription then delivers `OrderShipped` again, up to its retry limit.

To apply the events of one entity in order, set `sequential_by` to a field that every handled event has, such as `sequential_by="product_id"`. [Sequential processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md) states which brokers and subscriptions support it.

## Handle an error

Catch the errors you expect, such as `ObjectNotFoundError`. Log any other error and raise it again, so that the server can retry the event:

The elements this example uses

```
import logging

from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field

logger = logging.getLogger(__name__)

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: str
    price: float


class ProductAdded(Event, part_of=Product):
    product_id: str
    name: str
    price: float
    stock_quantity: int = 0


class ProductInventory(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    price: float | None = None
    stock_quantity: int = 0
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

## Delete a record

Filter the repository's query, and call `delete()`. It returns the number of records it deleted:

The elements this example uses

```
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Shop")


class Order(Aggregate):
    customer_name: str


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_name: str


class OrderDelivered(Event, part_of=Order):
    order_id: str


class ActiveOrder(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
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

When the filter can match more records than the projection's `limit`, which is 100 by default, call `.limit(None)` before `delete()`. Otherwise `delete()` removes only the first records, up to the limit.

## Put the steps together

Here two projectors fill two projections from one aggregate:

```
import datetime

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import auto, field

domain = Domain()

# Process events and commands synchronously for demonstration
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


type ProductId = str


class Product(Aggregate):
    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0

    def adjust_stock(self, quantity):
        self.stock_quantity += quantity
        self.raise_(
            StockAdjusted(
                product_id=self.product_id,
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
                product_id=product.product_id,
                name=product.name,
                description=product.description,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product


class ProductAdded(Event, part_of=Product):
    product_id: ProductId
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0


class StockAdjusted(Event, part_of=Product):
    product_id: ProductId
    quantity: int
    new_stock_quantity: int


class ProductInventory(Projection):
    """Projection for product inventory data optimized for querying."""

    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0
    last_updated: datetime.datetime | None = None


class ProductCatalog(Projection):
    """Projection for product catalog data optimized for browsing."""

    product_id: ProductId = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    in_stock: str = field(choices=["YES", "NO"], default="YES")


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

        inventory = inventory_repo.get(product.product_id)
        catalog = catalog_repo.get(product.product_id)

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
        inventory = inventory_repo.get(product.product_id)
        catalog = catalog_repo.get(product.product_id)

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
        inventory = inventory_repo.get(product.product_id)
        catalog = catalog_repo.get(product.product_id)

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

## Test a projector

To test one method, create an event and call the method with it:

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

To test the whole flow, save an aggregate that raises the event, and read the projection:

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

    inventory = inventory_view.get(product.product_id)
    catalog = catalog_view.get(product.product_id)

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
