from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
