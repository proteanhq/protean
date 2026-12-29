from protean import Aggregate, Command, Domain, Entity

domain = Domain(name="Ordering")


# --8<-- [start:place_order]
from protean.fields import HasMany, List, ValueObjectFromEntity, field


class Order(Aggregate):
    customer_id: str
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_id: str = field(max_length=50)
    quantity: int | None = field(min_value=1, default=None)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: List(content_type=ValueObjectFromEntity(OrderItem))


# --8<-- [end:place_order]

domain.init()
