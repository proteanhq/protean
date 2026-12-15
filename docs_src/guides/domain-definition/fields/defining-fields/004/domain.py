# --8<-- [start:full]
from typing import Annotated

from pydantic import Field

from protean import Aggregate, Domain
from protean.fields import Boolean, Float, String

domain = Domain()


class Product(Aggregate):
    # Annotation style (recommended)
    name: String(max_length=50, required=True)
    sku: String(max_length=20, unique=True)

    # Assignment style
    price = Float(min_value=0)
    in_stock = Boolean(default=True)

    # Raw Pydantic
    metadata: Annotated[dict, Field(default_factory=dict)]


# --8<-- [end:full]

domain.init()
