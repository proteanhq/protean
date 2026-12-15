# --8<-- [start:elements]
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


# --8<-- [end:elements]


# --8<-- [start:projector]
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


# --8<-- [end:projector]

domain.init()
