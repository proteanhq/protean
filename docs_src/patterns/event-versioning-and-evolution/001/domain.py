from protean import Aggregate, Domain, Event
from protean.fields import Auto, Float, Identifier, List, String

domain = Domain(name="DiscountCodes")


# --8<-- [start:problem]
class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)
    discount_code: String()


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)
    total: Float(required=True)
    discount_code: String()  # New field


# --8<-- [end:problem]

domain.init()
