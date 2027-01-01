from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    for _outer in ("first", "second"):
        for _inner in ("first",):
            domain.aggregate(Order, stream_category=stream)
        stream = "orders"
