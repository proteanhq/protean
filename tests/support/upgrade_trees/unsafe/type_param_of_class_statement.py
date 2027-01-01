from protean import Domain

domain = Domain(name="Shop")
T = "orders"


class Order[T]:
    named = True


domain.aggregate(Order, stream_category=str(T))
