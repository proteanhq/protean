from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    subtotal: Float(default=0.0)
    tax: Float(default=0.0)
    shipping: Float(default=0.0)
    status: String(max_length=20, default="draft")

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_name=self.customer_name,
                subtotal=self.subtotal,
                tax=self.tax,
                shipping=self.shipping,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_name: String(max_length=100)
    subtotal: Float()
    tax: Float()
    shipping: Float()


# --8<-- [start:after]
class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    customer_name: String(max_length=100)
    subtotal: Float()
    tax: Float()
    shipping: Float()
    total: Float()
    status: String(max_length=20)


# --8<-- [end:after]


# --8<-- [start:projector]
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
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
