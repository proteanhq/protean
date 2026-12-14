from protean.core.aggregate import BaseAggregate


def test_orders(test_domain, category):
    class Order(BaseAggregate):
        pass

    test_domain.register(Order, stream_category=category)
