from protean.core.aggregate import BaseAggregate


def test_orders(test_domain):
    CATEGORY = "orders"

    class Order(BaseAggregate):
        pass

    CATEGORY = "carts"
    test_domain.register(Order, stream_category=CATEGORY)
