from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    if domain.name == "Shop":
        stream = "orders"
    domain.aggregate(Order, stream_category=stream)
