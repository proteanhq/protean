"""Orders declared on a fixture domain."""


class Order:
    pass


def test_order(test_domain):
    test_domain.aggregate(Order)
