from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import Float, Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    amount = Float(required=True)


# --8<-- [start:upcaster]
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data.pop("legacy_code", None)
        return data


# --8<-- [end:upcaster]

domain.init()
