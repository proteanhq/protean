# --8<-- [start:elements]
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


# --8<-- [end:elements]


# --8<-- [start:projector]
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


# --8<-- [end:projector]

domain.init()
