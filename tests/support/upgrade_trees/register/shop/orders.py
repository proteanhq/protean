from protean.core.aggregate import BaseAggregate
from shop.domain import shop


class Order(BaseAggregate):
    pass


shop.register(Order, stream_category="orders")


class Cart:
    pass


shop.aggregate(Cart, stream_category="carts")
