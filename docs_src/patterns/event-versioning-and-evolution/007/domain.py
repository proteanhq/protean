from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

# --8<-- [start:domain]
# A later release that adds OrderPlacedV2 and deprecates OrderPlaced
domain = Domain(name="DeprecatedEvent")
# --8<-- [end:domain]


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None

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
    order_id: OrderId
    customer_id: str
    line_items: list[Any]
    subtotal: float
    tax: float
    total: float
    currency: str


# --8<-- [start:deprecated]
class OrderPlaced(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by=OrderPlacedV2,
):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


# --8<-- [end:deprecated]

domain.init()
