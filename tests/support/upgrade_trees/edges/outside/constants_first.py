STATUSES = ("new", "paid")


class Order:
    pass


def test_order(test_domain):
    test_domain.aggregate(Order)
