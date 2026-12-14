from protean.core.aggregate import BaseAggregate


def test_orders(test_domain):
    class Order(BaseAggregate):
        pass

    if test_domain:
        CATEGORY = "orders"
    test_domain.register(Order, stream_category=CATEGORY)
