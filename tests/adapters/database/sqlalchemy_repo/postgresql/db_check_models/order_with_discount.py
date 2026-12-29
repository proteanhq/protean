from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)
    discount: int | None = None
