# --8<-- [start:full]
from __future__ import annotations

from typing import Annotated

from pydantic import Field

from protean import Aggregate, Domain
from protean.fields import Float, String, field

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: String(max_length=50, required=True)
    price = Float(min_value=0)
    stock: int = field(default=0)
    metadata: Annotated[dict, Field(default_factory=dict)]


# --8<-- [end:full]

domain.init()
