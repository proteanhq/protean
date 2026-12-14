from shop.domain import shop

from protean.core.aggregate import BaseAggregate


class Order(BaseAggregate):
    pass


shop.register(Order, stream_category="orders")
