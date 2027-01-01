from protean import Domain

domain = Domain(name="Shop")


class Order:
    named = True


class Holder[T]:
    def register(self):
        domain.aggregate(Order, stream_category=str(T))
