from protean import Aggregate


class Base(Aggregate):
    pass


def test_concrete(test_domain):
    test_domain.register(Base)
    assert Base.meta_.abstract is False


def test_orders(test_domain):
    test_domain.register(Base, abstract=True)
    assert Base.meta_.abstract is True
