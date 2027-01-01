stream = "module"


def test_order(test_domain):
    stream = "function"

    class Order:
        named = stream

    class Holder:
        test_domain.aggregate(Order, stream_category=stream)
        stream = "orders"
