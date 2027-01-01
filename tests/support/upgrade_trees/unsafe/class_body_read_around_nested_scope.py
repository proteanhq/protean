from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Payment:
    named = True


class Refund:
    named = True


class Holder[Kind]:
    stream = "orders"
    domain.aggregate(Order, stream_category=max(["m"], key=lambda _, name=stream: name))
    domain.aggregate(Payment, stream_category="".join(part for part in stream))
    domain.aggregate(Refund, stream_category=max(["m"], key=lambda _: str(Kind)))
