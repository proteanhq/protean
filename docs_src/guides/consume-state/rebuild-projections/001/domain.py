# --8<-- [start:model]
from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


# --8<-- [start:identity]
type OrderId = str


# --8<-- [end:identity]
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

    def ship(self) -> None:
        self.status = "shipped"
        self.raise_(OrderShipped(order_id=self.order_id))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None


class OrderShipped(Event, part_of=Order):
    order_id: OrderId


# --8<-- [end:model]


# --8<-- [start:before]
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


# --8<-- [end:before]


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
        repo.add(
            OrderSummary(
                order_id=event.order_id,
                customer_name=event.customer_name,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )


domain.init()
