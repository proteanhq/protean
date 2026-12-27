from protean.fields import List
from protean.fields.embedded import ValueObject as ValueObjectField
from shop.domain import shop
from shop.orders import Address, Order


@shop.command(part_of=Order)
class PlaceOrder:
    address = ValueObjectField(Address, required=True)
    stops = List(content_type=ValueObjectField(Address))


@shop.event(part_of=Order)
class OrderPlaced:
    address = ValueObjectField(Address)
    stops = List(content_type=ValueObjectField(Address), required=True)
