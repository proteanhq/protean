import decimal

from protean import Aggregate, Domain

domain = Domain(name="Catalog")


# --8<-- [start:decimal]
from protean.fields import field


class Product(Aggregate):
    price: decimal.Decimal | None = field(
        precision=19, scale=4, min_value=0, default=None
    )


# --8<-- [end:decimal]

domain.init()
