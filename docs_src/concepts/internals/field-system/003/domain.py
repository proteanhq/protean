from protean import Aggregate, Domain, Entity

domain = Domain(name="FieldStyles")


class Catalogue(Aggregate):
    pass


# isort: split

# --8<-- [start:three_styles]
from protean.fields import field


class Product(Entity, part_of=Catalogue):
    name: str | None = field(max_length=50, default=None)  # annotation
    price: float | None = field(min_value=0, default=None)  # assignment
    sku: str | None = None  # plain type


# --8<-- [end:three_styles]

domain.init()
