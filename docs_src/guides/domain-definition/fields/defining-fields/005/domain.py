# --8<-- [start:full]
from __future__ import annotations

from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalog")


# --8<-- [start:product]
class Product(Aggregate):
    name: str = field(max_length=50)
    price: float | None = field(min_value=0, default=None)
    stock: int = field(default=0)
    metadata: dict[str, Any] = field(default_factory=dict)


# --8<-- [end:product]
# --8<-- [end:full]

domain.init()
