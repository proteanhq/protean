class Order:
    pass


def test_order(test_domain):
    class Order:
        pass

    class Holder:
        Order = test_domain.aggregate(Order)
