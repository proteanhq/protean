from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Order(Aggregate, database="shop"):
    name: str | None = field(max_length=50, default=None)
    discount: int | None = None
