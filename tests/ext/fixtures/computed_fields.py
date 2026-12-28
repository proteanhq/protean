"""Type checkers read a ``@computed`` value as the type its method returns.

``test_computed_typing.py`` runs mypy and pyright on this file. pytest does not
collect it.
"""

from decimal import Decimal
from typing import reveal_type

from protean import Aggregate, ValueObject
from protean.fields import computed


class Money(ValueObject):
    amount: Decimal

    @computed
    def rounded(self) -> int:
        return round(self.amount)


class Order(Aggregate):
    price: Money

    @computed
    def total(self) -> Decimal:
        return self.price.amount * 2

    @computed
    def note(self) -> str | None:
        return None


order = Order(price=Money(amount=Decimal(5)))
reveal_type(order.total)
reveal_type(order.note)
reveal_type(order.price.rounded)
