from protean import value_object_from_entity
from protean.fields import ValueObjectFromEntity
from shop.domain import shop
from shop.items import Order, OrderItem

ItemVO = value_object_from_entity(OrderItem, exclude={"price"})
shop.register(ItemVO)


@shop.command(part_of=Order)
class PlaceOrder:
    item = ValueObjectFromEntity(OrderItem)
