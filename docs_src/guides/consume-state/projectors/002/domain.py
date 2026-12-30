# --8<-- [start:elements]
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


# --8<-- [end:elements]


# --8<-- [start:cross_aggregate]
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


# --8<-- [end:cross_aggregate]


# --8<-- [start:stream_categories]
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


# --8<-- [end:stream_categories]

domain.init()
