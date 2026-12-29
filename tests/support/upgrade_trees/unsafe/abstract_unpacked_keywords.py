from protean import Aggregate

OPTIONS = {"abstract": True}


def test_orders(test_domain):
    class Base(Aggregate, **OPTIONS):
        pass

    test_domain.register(Base, stream_category="base")
