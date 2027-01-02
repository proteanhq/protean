from decimal import Decimal

from protean import Aggregate
from protean.fields import field


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    price: Decimal | None = None
