def test_order(test_domain):
    stream = "function"

    class Order:
        named = True

    class Holder:
        nonlocal stream
        stream = "holder"

        class Inner:
            test_domain.aggregate(Order, stream_category=stream)
