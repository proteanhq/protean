from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=100)
    subtotal: float = 0.0
    tax: float = 0.0
    shipping: float = 0.0
    status: str = field(max_length=20, default="draft")

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_name=self.customer_name,
                subtotal=self.subtotal,
                tax=self.tax,
                shipping=self.shipping,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None


# --8<-- [start:after]
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


# --8<-- [end:after]


# --8<-- [start:projector]
from protean.exceptions import ObjectNotFoundError


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
        # A rebuild may already hold this row: the server also delivers the
        # events that were written while it was stopped
        try:
            repo.get(event.order_id)
            return
        except ObjectNotFoundError:
            pass
        repo.add(
            OrderSummary(
                order_id=event.order_id,
                customer_name=event.customer_name,
                subtotal=event.subtotal,
                tax=event.tax,
                shipping=event.shipping,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )


# --8<-- [end:projector]


# --8<-- [start:rebuild]
def rebuild_order_summary():
    with domain.domain_context():
        result = domain.rebuild_projection(OrderSummary)

        print(f"Events dispatched: {result.events_dispatched}")
        print(f"Events skipped:    {result.events_skipped}")
        print(f"Errors:            {result.errors}")
        print(f"Success:           {result.success}")
    return result


# --8<-- [end:rebuild]

domain.init()
