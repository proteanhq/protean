from orders import Order


def test_orders(test_domain):
    test_domain.register(Order, internal=True)
