"""An entity that holds child entities, and a command that carries it."""

from protean import Aggregate, Command, CommandHandler, Domain, Entity, handle
from protean.fields import (
    HasMany,
    Identifier,
    Integer,
    List,
    String,
    ValueObjectFromEntity,
)

d = Domain(name="shop")


class Order(Aggregate, domain=d):
    items = HasMany("OrderItem")


class OrderItem(Entity, domain=d, part_of=Order):
    sku = String(max_length=20, required=True)
    quantity = Integer(default=1, min_value=1)
    parts = HasMany("Part")


# The command that carries the items.
class PlaceOrder(Command, domain=d, part_of=Order):
    order_id = Identifier(identifier=True)
    items = List(content_type=ValueObjectFromEntity(OrderItem))


class Orders(CommandHandler, domain=d, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(id=command.order_id, items=items)
        d.repository_for(Order).add(order)


class Part(Entity, domain=d, part_of=OrderItem):
    count = Integer()
