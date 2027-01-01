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


class Cart:
    named = True


class Holder[stream]:
    """Orders."""

    domain.aggregate(Order, stream_category=__qualname__)
    domain.aggregate(Payment, stream_category=__module__)
    domain.aggregate(Refund, stream_category=__firstlineno__)  # noqa: F821
    domain.aggregate(Invoice, stream_category=__doc__)
    domain.aggregate(Cart, stream_category=stream)
