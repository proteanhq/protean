from protean import Aggregate, Domain, Subscriber
from protean.fields import field
from protean.utils.globals import current_domain

domain = Domain(name="Shipping")


# --8<-- [start:shipment]
class Shipment(Aggregate):
    order_id: str
    items: list[str] = field(default_factory=list)


# --8<-- [end:shipment]


# --8<-- [start:subscriber]
class OrderSubscriber(Subscriber, stream="orders", idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.repository_for(Shipment).add(
            Shipment(order_id=payload["order_id"], items=payload["items"])
        )


# --8<-- [end:subscriber]

domain.init()
