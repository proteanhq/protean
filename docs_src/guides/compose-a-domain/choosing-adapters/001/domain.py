from protean import Domain, Projection
from protean.fields import auto, field

domain = Domain()


# --8<-- [start:named-database]
class ProductSearchIndex(Projection, database="search"):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=200, default=None)
    description: str | None = None


# --8<-- [end:named-database]

domain.init()
