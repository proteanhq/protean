from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str | None = field(max_length=50, unique=True, default=None)
    status: str | None = field(max_length=10, unique=True, default=None)
