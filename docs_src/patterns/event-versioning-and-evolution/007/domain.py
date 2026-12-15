from protean import Aggregate, Domain, Event
from protean.fields import Auto, Float, Identifier, List, String

# --8<-- [start:domain]
# A later release that adds OrderPlacedV2 and deprecates OrderPlaced
domain = Domain(name="DeprecatedEvent")
# --8<-- [end:domain]


class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier()

    def place(self, items, total):
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                items=items,
                total=total,
            )
        )


class OrderPlacedV2(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    line_items: List(required=True)
    subtotal: Float(required=True)
    tax: Float(required=True)
    total: Float(required=True)
    currency: String(required=True)


# --8<-- [start:deprecated]
class OrderPlaced(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by=OrderPlacedV2,
):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    items = List(required=True)
    total = Float(required=True)


# --8<-- [end:deprecated]

domain.init()
