from protean.core.aggregate import BaseAggregate


def test_orders(test_domain):
    class Order(BaseAggregate):
        pass

    test_domain.register(Order, abstract=False)
