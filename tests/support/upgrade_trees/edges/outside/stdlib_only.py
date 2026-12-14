import os


class Order:
    path = os.sep


def test_order(test_domain):
    test_domain.aggregate(Order)
