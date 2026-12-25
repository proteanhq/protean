from protean import Aggregate, Command
from protean.fields import Auto, DateTime, Identifier, String


class Order(Aggregate):
    order_id = Auto(identifier=True)
    ref = Auto()
    customer_id = Identifier()
    placed_at = DateTime(auto_now_add=True)
    updated_at = DateTime(auto_now=True)


class Product(Aggregate):
    sku = String(max_length=20, identifier=True)


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)
