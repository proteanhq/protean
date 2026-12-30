from typing import Any

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="TolerantReader")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float
    discount_code: str | None = None


# --8<-- [start:handler]
class Analytics(Aggregate):
    order_id: OrderId
    total: float | None = None
    channel: str | None = None
    has_discount: bool | None = None
    currency: str | None = None


class AnalyticsEventHandler(
    EventHandler,
    part_of=Analytics,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def track_order(self, event: OrderPlaced):
        # Use getattr with defaults for fields that may not exist
        channel = getattr(event, "channel", "unknown")
        discount = getattr(event, "discount_code", None)
        currency = getattr(event, "currency", "USD")

        self._record_analytics(
            order_id=event.order_id,
            total=event.total,
            channel=channel,
            has_discount=discount is not None,
            currency=currency,
        )

    # --8<-- [end:handler]

    def _record_analytics(self, **values):
        current_domain.repository_for(Analytics).add(Analytics(**values))


domain.init()
