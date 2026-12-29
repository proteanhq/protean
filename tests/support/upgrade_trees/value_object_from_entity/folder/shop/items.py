from protean.fields import HasMany, Integer
from shop.domain import shop


@shop.aggregate
class Order:
    items = HasMany("OrderItem")


@shop.entity(part_of=Order)
class OrderItem:
    quantity = Integer()
    price = Integer()
