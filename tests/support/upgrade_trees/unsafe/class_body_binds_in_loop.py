from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    for label in ("first", "second"):
        if label == "second":
            domain.aggregate(Order, stream_category=stream)
        stream = "orders"
