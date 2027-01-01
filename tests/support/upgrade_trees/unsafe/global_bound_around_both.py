stream = "module"


class TestOrder:
    global stream
    stream = "orders"

    def test_order(self, test_domain):
        class Order:
            named = True

        test_domain.aggregate(Order, stream_category=stream)
