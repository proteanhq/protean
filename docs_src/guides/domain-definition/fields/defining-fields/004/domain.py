# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Product(Aggregate):
    # Annotation style (recommended)
    name: str = field(max_length=50)
    sku: str | None = field(max_length=20, unique=True, default=None)

    # Assignment style
    price: float | None = field(min_value=0, default=None)
    in_stock: bool = True

    # Plain type
    metadata: dict[str, Any] = field(default_factory=dict)


# --8<-- [end:full]

domain.init()
