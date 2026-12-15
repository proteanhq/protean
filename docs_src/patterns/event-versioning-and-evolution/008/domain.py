from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import Auto, Float, Identifier, List, String

domain = Domain(name="UpcastOrders")


class Order(Aggregate):
    order_id: Auto(identifier=True)


# --8<-- [start:import]

# --8<-- [end:import]


# --8<-- [start:upcasters]
# Current event definition (v3)
class OrderPlaced(Event, part_of=Order):
    __version__ = 3
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    line_items = List(required=True)
    subtotal = Float(required=True)
    tax = Float(required=True)
    total = Float(required=True)
    currency = String(required=True)


# v1 → v2: added currency field
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


# v2 → v3: renamed 'items' to 'line_items', split total into subtotal + tax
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


# --8<-- [end:upcasters]

domain.init()
