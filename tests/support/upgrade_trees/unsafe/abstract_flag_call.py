from protean import Aggregate


def test_orders(test_domain, flag):
    class Base(Aggregate):
        pass

    test_domain.register(Base, abstract=flag)
