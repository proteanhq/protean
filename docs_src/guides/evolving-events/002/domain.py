"""The Ordering domain after evolving `OrderPlaced` to v3.

Two rounds of change land here:

* v1 -> v2: rename `customer_name` to `customer`, add `currency` (with a
  default), and register an upcaster.
* v2 -> v3: add an optional `placed_at`, and register a second upcaster.

`OrderCreated` is an older event that has been deprecated and superseded by
`OrderPlaced`.
"""

# --8<-- [start:v3]
from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.fields import DateTime, Identifier, Integer, String
from protean.utils.mixins import handle

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 3
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)
    customer = String(required=True, renamed_from=["customer_name"])
    currency = String(default="USD")
    placed_at = DateTime()


# --8<-- [end:v3]


# --8<-- [start:deprecated]
class OrderCreated(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by="OrderPlaced",
):
    order_id = Identifier(identifier=True)


# --8<-- [end:deprecated]


class OrderNotifications(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


# --8<-- [start:upcasters]
class OrderPlacedV1toV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data["customer"] = data.pop("customer_name")
        data.setdefault("currency", "USD")
        return data


class OrderPlacedV2toV3(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data: dict) -> dict:
        data.setdefault("placed_at", None)
        return data


# --8<-- [end:upcasters]

domain.init()
