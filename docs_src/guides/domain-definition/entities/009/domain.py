from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


# --8<-- [start:explicit_reference]
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    # Creates shadow field 'parent_order_id' instead of 'order_id'


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItem] = field(via="parent_order_id", default_factory=list)


# --8<-- [end:explicit_reference]

domain.init()
