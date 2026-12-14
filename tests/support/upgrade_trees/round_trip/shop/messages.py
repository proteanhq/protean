from protean.fields import Identifier
from shop.domain import shop
from shop.orders import Order


@shop.command(part_of=Order)
class PlaceOrder:
    order_id = Identifier(identifier=True)


@shop.event(part_of=Order)
class OrderPlaced:
    __version__ = 2
    order_id = Identifier(identifier=True)
