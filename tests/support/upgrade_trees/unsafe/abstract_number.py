from protean import Aggregate


def test_orders(test_domain):
    class Base(Aggregate):
        pass

    test_domain.register(Base, abstract=1)
