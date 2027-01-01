from __future__ import annotations

from protean import Domain

domain = Domain(name="Shop")
field: int


class Order:
    named = True


class Holder:
    domain.aggregate(Order, stream_category=__annotations__["field"])

    def total(self):
        amount: int = 1
        return amount
