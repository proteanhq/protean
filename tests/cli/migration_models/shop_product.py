from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Product(Aggregate, database="shop"):
    name: str | None = field(max_length=50, default=None)
