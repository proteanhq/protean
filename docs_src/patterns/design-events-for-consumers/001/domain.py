from protean import Aggregate, Domain, Event
from protean.fields import (
    Auto,
    DateTime,
    Float,
    Identifier,
    Integer,
    List,
    String,
)

domain = Domain(name="DeltaEvents")


# --8<-- [start:delta_events]
class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    customer_name: String(required=True)
    customer_email: String(required=True)
    items: List(required=True)
    total: Float(required=True)
    placed_at: DateTime(required=True)


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    customer_email: String(required=True)
    tracking_number: String(required=True)
    carrier: String(required=True)
    shipped_at: DateTime(required=True)


class OrderItemAdded(Event, part_of=Order):
    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    product_name: String(required=True)
    quantity: Integer(required=True)
    unit_price: Float(required=True)
    new_total: Float(required=True)


# --8<-- [end:delta_events]

domain.init()
