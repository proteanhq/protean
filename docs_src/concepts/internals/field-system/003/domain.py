from protean import Aggregate, Domain, Entity

domain = Domain(name="FieldStyles")


class Catalogue(Aggregate):
    pass


# isort: split

# --8<-- [start:three_styles]
from protean.fields import Float, String


class Product(Entity, part_of=Catalogue):
    name: String(max_length=50)  # annotation
    price = Float(min_value=0)  # assignment
    sku: str | None = None  # plain type


# --8<-- [end:three_styles]

domain.init()
