from protean import Aggregate


def test_orders(test_domain):
    @test_domain.aggregate(internal=True)
    class Order:
        pass

    class Payment(Aggregate):
        pass

    test_domain.register(Payment, internal=True, auto_generated=True)

    class Refund(Aggregate):
        pass

    test_domain.register(Refund, internal=False)

    class Invoice(Aggregate):
        pass

    test_domain.register(Invoice, framework=True)

    @test_domain.aggregate
    class Cart:
        pass

    test_domain.register(Cart, internal=True)
