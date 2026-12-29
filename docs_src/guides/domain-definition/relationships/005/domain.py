from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:entity]
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)
    # Creates shadow field named 'order_number' instead of 'order_id'


class Order(Aggregate):
    items: list[OrderItem] = field(via="order_number", default_factory=list)


# --8<-- [end:entity]

domain.init()
