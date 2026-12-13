from protean import Aggregate
from shop.domain import shop


class Order(Aggregate):
    pass


shop.register(Order, stream_category="orders")
