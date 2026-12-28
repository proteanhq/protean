from protean import Aggregate, Command, Entity, Event, Index, Projection
from protean.fields import Auto, Identifier, String, Text
from protean.fields import Identifier as I


def next_code():
    return "x"


class Order(Aggregate, indexes=(Index("customer_id"),)):
    code = I(identifier=True, default=next_code)  # IDENTIFIER_NEEDS_MAX_LENGTH
    ref = Identifier(unique=True)  # IDENTIFIER_NEEDS_MAX_LENGTH
    customer_id = Identifier()  # IDENTIFIER_NEEDS_MAX_LENGTH
    buyer_id = Identifier()


class Product(Aggregate):
    sku = String(identifier=True)  # IDENTIFIER_NEEDS_MAX_LENGTH


class Page(Entity, part_of=Product):
    slug = Text(identifier=True)  # IDENTIFIER_NEEDS_MAX_LENGTH


class Bounded(Aggregate):
    sku = String(max_length=20, identifier=True)


class BoundedKey(Aggregate):
    key = Identifier(identifier=True, max_length=20)


class Generated(Aggregate):
    key = Auto(identifier=True)


class Ticket(Aggregate):
    ticket_id = Identifier(identifier=True, default="7")  # IDENTIFIER_NEEDS_MAX_LENGTH


class Coupon(Aggregate):
    code = Identifier(identifier=True, default=None)  # IDENTIFIER_NEEDS_MAX_LENGTH


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)


class CachedOrder(Projection, cache="default"):
    order_id = Identifier(identifier=True)


class CachedCode(Projection, cache="default"):
    code = String(identifier=True)


class OrderList(Projection):
    code = String(identifier=True)  # IDENTIFIER_NEEDS_MAX_LENGTH
