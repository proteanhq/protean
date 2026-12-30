from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import auto

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id: str
    amount: float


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
