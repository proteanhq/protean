from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import Dict, Identifier, Integer, List

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    items = List(content_type=Dict)
    line_item_count = Integer(required=True)


# --8<-- [start:upcaster]
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["line_item_count"] = len(data.get("items", []))
        return data


# --8<-- [end:upcaster]

domain.init()
