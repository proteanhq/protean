from protean import Domain

domain = Domain(name="Shop")


class Order:
    named = True


def setup[T]():
    class Holder:
        domain.aggregate(Order, stream_category=str(T))
