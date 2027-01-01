from typing import Any

from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import auto

domain = Domain(name="UpcastOrders")


# --8<-- [start:import]

# --8<-- [end:import]


# --8<-- [start:upcasters]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# Current event definition (v3)
class OrderPlaced(Event, part_of=Order):
    __version__ = 3
    order_id: OrderId
    customer_id: str
    line_items: list[Any]
    subtotal: float
    tax: float
    total: float
    currency: str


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
