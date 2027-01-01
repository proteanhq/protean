from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    stream = "orders"

    def register(self):
        domain.aggregate(Order, stream_category=stream)
