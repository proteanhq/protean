from protean import Domain

domain = Domain(name="Shop")


class Order:
    named = True


class Holder:
    stream = "orders"
    domain.aggregate(Order, stream_category=stream)
