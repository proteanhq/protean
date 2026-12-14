from shop.fixtures import shop_domain

from protean.core.aggregate import BaseAggregate

CATEGORY = "orders"


class Order(BaseAggregate):
    pass


shop_domain.register(Order, stream_category=CATEGORY)
