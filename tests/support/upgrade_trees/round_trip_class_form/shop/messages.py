from protean import Command, Event
from protean.fields import field
from shop.orders import Order


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id: str = field(identifier=True)
