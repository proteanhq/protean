# --8<-- [start:full]
from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


# --8<-- [start:after]
class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    amount = Float(required=True)
    currency = String(required=True)


# --8<-- [end:after]


# --8<-- [start:upcaster]
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        # All orders before v2 were in USD
        data["currency"] = "USD"
        return data


# --8<-- [end:upcaster]
# --8<-- [end:full]

domain.init()
