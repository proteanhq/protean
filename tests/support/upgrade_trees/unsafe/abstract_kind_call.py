from protean import Aggregate


def test_orders(test_domain):
    class Base(Aggregate, abstract=True):
        pass

    test_domain.aggregate(Base)
