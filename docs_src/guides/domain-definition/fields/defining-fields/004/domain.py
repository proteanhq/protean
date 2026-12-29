# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Product(Aggregate):
    # Text with a length rule
    name: str = field(max_length=50)
    sku: str | None = field(max_length=20, unique=True, default=None)

    # A number rule and a plain default
    price: float | None = field(min_value=0, default=None)
    in_stock: bool = True

    # Free-form JSON
    metadata: dict[str, Any] = field(default_factory=dict)


# --8<-- [end:full]

domain.init()
