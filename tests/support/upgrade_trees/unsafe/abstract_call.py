from protean.core.aggregate import BaseAggregate


def test_orders(test_domain):
    class Base(BaseAggregate):
        pass

    test_domain.register(Base, abstract=True)
    assert Base.meta_.abstract is True
