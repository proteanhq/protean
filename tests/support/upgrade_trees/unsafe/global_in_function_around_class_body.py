from protean import Domain

stream = "module"


def test_order():
    domain = Domain(name="Shop")
    stream = "function"

    class Order:
        named = stream

    def register():
        global stream

        class Holder:
            domain.aggregate(Order, stream_category=stream)
