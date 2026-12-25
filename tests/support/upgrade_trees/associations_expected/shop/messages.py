from protean import Command, Event
from protean.fields import field
from shop.orders import Address, Order


class PlaceOrder(Command, part_of=Order):
    address: Address
    stops: list[Address] = field(default_factory=list)


class OrderPlaced(Event, part_of=Order):
    address: Address | None = None
    stops: list[Address]
