def test_order(test_domain, Order):
    test_domain.aggregate(Order)

    class Order:
        pass
