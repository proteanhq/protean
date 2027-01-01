from protean import Domain

domain = Domain(name="Shop")


class Order:
    named = True


class Holder[T]:
    class Inner:
        domain.aggregate(Order, stream_category=max(["m"], key=lambda _: str(T)))
