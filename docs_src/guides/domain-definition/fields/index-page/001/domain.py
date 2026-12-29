from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalog")


# --8<-- [start:product]
class Product(Aggregate):
    name: str = field(max_length=50)  # annotation (recommended)
    price: float | None = field(min_value=0, default=None)  # assignment


# --8<-- [end:product]

domain.init()
