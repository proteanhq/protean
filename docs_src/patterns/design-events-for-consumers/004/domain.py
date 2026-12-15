from protean import Aggregate, Domain, Event
from protean.fields import Auto, Identifier

domain = Domain(name="EventIdentifiers")


class Order(Aggregate):
    order_id: Auto(identifier=True)


# --8<-- [start:identifiers]
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)  # This aggregate
    customer_id: Identifier(required=True)  # Referenced aggregate
    shipping_address_id: Identifier()  # Referenced aggregate


# --8<-- [end:identifiers]

domain.init()
