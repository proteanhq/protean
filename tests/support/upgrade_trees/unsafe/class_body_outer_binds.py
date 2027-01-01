from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    stream = "orders"

    class Inner:
        domain.aggregate(Order, stream_category=stream)
