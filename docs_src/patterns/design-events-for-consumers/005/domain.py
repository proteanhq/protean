import datetime
from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="ConsumerFields")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:consumer_fields]
# Notification handler needs: customer_email, customer_name, order summary
# Projector needs: order details for the read model
# Loyalty handler needs: customer_id, total (to calculate points)
# Analytics handler needs: items, total, placed_at (for reporting)


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_name: str  # For notifications
    customer_email: str  # For notifications
    items: list[Any]  # For projections, analytics
    total: float  # For loyalty, analytics
    placed_at: datetime.datetime  # For analytics, projections


# --8<-- [end:consumer_fields]

domain.init()
