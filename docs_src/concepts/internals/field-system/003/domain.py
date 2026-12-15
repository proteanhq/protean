from protean import Aggregate, Domain, Entity

domain = Domain(name="FieldStyles")


class Catalogue(Aggregate):
    pass


# isort: split

# --8<-- [start:four_styles]
from typing import Annotated

from pydantic import Field

from protean.fields import Float, String


class Product(Entity, part_of=Catalogue):
    name: String(max_length=50)  # annotation
    price = Float(min_value=0)  # assignment
    sku: str | None = None  # plain type
    metadata: Annotated[dict, Field(default_factory=dict)]  # raw Pydantic


# --8<-- [end:four_styles]

domain.init()
