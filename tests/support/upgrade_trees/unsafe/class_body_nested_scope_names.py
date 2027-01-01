from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


class Payment:
    named = True


class Refund:
    named = True


class Invoice:
    named = True


class Holder:
    stream = "orders"
    domain.aggregate(Order, stream_category=max(["module"], key=lambda stream: stream))
    domain.aggregate(Payment, stream_category=max(["m"], key=lambda _: stream))
    domain.aggregate(Refund, stream_category="".join(stream for stream in "module"))
    domain.aggregate(Invoice, stream_category="".join(stream for _ in "m"))
