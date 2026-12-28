"""An assignment to a ``@computed`` value, which pyright reports.

``test_computed_typing.py`` runs pyright on this file. pytest does not collect it.
"""

from protean import Aggregate
from protean.fields import computed


class Order(Aggregate):
    price: int

    @computed
    def total(self) -> int:
        return self.price * 2


Order(price=1).total = 5
