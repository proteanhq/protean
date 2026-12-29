from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalog")


# --8<-- [start:product]
class Product(Aggregate):
    name: str = field(max_length=50)
    price: float | None = field(min_value=0, default=None)


# --8<-- [end:product]

domain.init()
