# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.fields import Boolean, Float, String, field

domain = Domain()


class Product(Aggregate):
    # Annotation style (recommended)
    name: String(max_length=50, required=True)
    sku: String(max_length=20, unique=True)

    # Assignment style
    price = Float(min_value=0)
    in_stock = Boolean(default=True)

    # Plain type
    metadata: dict[str, Any] = field(default_factory=dict)


# --8<-- [end:full]

domain.init()
