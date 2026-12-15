from protean import Aggregate, Domain, Event
from protean.fields import Auto, DateTime, Float, Identifier, List, String

domain = Domain(name="SubsetConsumption")


# --8<-- [start:subset]
class Order(Aggregate):
    order_id: Auto(identifier=True)


class Shipment(Aggregate):
    shipment_id: Auto(identifier=True)


# Order domain publishes this
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    customer_email: String(required=True)
    items: List(required=True)
    subtotal: Float(required=True)
    tax: Float(required=True)
    total: Float(required=True)
    currency: String(required=True)
    discount_code: String()
    placed_at: DateTime(required=True)
    ip_address: String()
    user_agent: String()


# Fulfillment domain only needs this
class ExternalOrderPlaced(Event, part_of=Shipment):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)


# --8<-- [end:subset]

domain.init()
