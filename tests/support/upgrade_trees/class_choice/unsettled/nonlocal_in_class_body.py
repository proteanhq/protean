def test_order(test_domain):
    class Order:
        pass

    class Other:
        pass

    class Registry:
        nonlocal Order
        Order = Other

    test_domain.aggregate(Order)
