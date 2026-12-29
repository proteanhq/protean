from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Product(Aggregate):
    title: str | None = field(max_length=50, default=None)
