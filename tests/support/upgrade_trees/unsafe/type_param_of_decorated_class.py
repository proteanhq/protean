from protean import Domain

domain = Domain(name="Shop")
T = "orders"


@domain.aggregate(stream_category=str(T))
class Order[T]:
    named = True
