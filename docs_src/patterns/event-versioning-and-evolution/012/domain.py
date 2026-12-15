from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import Float, Identifier, List, String

domain = Domain(name="ReplayWithUpcasting")


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    line_items = List(required=True)
    subtotal = Float(required=True)
    tax = Float(required=True)
    total = Float(required=True)
    currency = String(required=True)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["line_items"] = data.pop("items", [])
        data["subtotal"] = data["total"]
        data["tax"] = 0.0
        return data


# --8<-- [start:aggregate]
class Order(Aggregate, event_sourced=True):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    items = List()
    total = Float()
    currency = String()

    @apply
    def on_order_placed(self, event: OrderPlaced):
        """Always receives current schema — upcasters handle old versions."""
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.line_items
        self.total = event.total
        self.currency = event.currency


# --8<-- [end:aggregate]

domain.init()
