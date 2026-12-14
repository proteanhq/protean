from protean.core.aggregate import BaseAggregate


class Order(BaseAggregate):
    pass


def test_orders(test_domain):
    category = "orders"
    test_domain.register(Order, stream_category=category)
