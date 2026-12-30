from protean import Aggregate, Domain, Entity

domain = Domain(name="FieldStyles")


class Catalogue(Aggregate):
    pass


# isort: split

# --8<-- [start:three_styles]
from protean.fields import field


class Product(Entity, part_of=Catalogue):
    name: str | None = field(max_length=50, default=None)  # a length rule
    price: float | None = field(min_value=0, default=None)  # a number rule
    sku: str | None = None  # no rule


# --8<-- [end:three_styles]

domain.init()
