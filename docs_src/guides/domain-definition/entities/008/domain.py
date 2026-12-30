from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


# --8<-- [start:automatic_reference]
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Automatically gets: order, the parent Order object
    # Automatically gets: order_id, a shadow field holding the order's id


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(default_factory=list)


# --8<-- [end:automatic_reference]

domain.init()
