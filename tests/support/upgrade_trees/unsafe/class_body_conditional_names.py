from __future__ import annotations

from protean import Domain

domain = Domain(name="Shop")


class Order:
    named = True


class Payment:
    named = True


class Generic[T]:
    domain.aggregate(Order, stream_category=str(__type_params__))  # noqa: F821


class Annotated:
    domain.aggregate(Payment, stream_category=__annotations__["field"])
    if True:
        field: int
