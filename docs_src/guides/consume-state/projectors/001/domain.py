# --8<-- [start:elements]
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


# --8<-- [end:elements]


# --8<-- [start:projectors]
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


# --8<-- [end:projectors]

domain.init()
