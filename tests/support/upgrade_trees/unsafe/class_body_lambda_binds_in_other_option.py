from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Holder:
    domain.aggregate(
        Order,
        provider=max(["m"], key=lambda _: (stream := "orders")),
        stream_category=stream,
    )
