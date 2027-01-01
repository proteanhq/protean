from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    domain.aggregate(Order, stream_category=stream)
    for stream in ("orders",):
        label = stream
