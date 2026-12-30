import datetime

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:order_item]
class OrderItem(Entity, part_of="Order"):
    quantity: int | None = None


# --8<-- [end:order_item]


# --8<-- [start:order]
class Order(Aggregate):
    ordered_at: datetime.datetime | None = None
    # Adds the shadow field `order_number` to OrderItem, in place of `order_id`
    items: list[OrderItem] = field(via="order_number", default_factory=list)


# --8<-- [end:order]

domain.init()
