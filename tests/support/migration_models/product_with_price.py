from protean import Aggregate
from protean.fields import field


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    price: int | None = None
