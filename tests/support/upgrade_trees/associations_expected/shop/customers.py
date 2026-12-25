from protean import Aggregate
from protean.fields import field


class Customer(Aggregate):
    customer_code: str = field(identifier=True, max_length=10)
    name: str | None = field(max_length=50, default=None)
