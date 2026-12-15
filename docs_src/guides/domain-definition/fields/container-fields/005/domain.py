from protean import Aggregate, Command, Domain, Entity

domain = Domain(name="Ordering")


# --8<-- [start:place_order]
from protean.fields import (
    HasMany,
    Identifier,
    Integer,
    List,
    String,
    ValueObjectFromEntity,
)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_id: String(max_length=50, required=True)
    quantity: Integer(min_value=1)


class PlaceOrder(Command, part_of=Order):
    customer_id: Identifier(required=True)
    items: List(content_type=ValueObjectFromEntity(OrderItem))


# --8<-- [end:place_order]

domain.init()
