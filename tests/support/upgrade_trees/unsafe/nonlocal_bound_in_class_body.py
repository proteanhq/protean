def test_order(test_domain):
    stream = "function"

    class Order:
        named = True

    class Holder:
        nonlocal stream
        stream = "holder"
        test_domain.aggregate(Order, stream_category=max(["m"], key=lambda _: stream))
