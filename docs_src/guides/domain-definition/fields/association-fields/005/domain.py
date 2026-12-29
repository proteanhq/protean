from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Catalog")


# --8<-- [start:via]
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    reviews: list["Review"] = field(via="product_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)


# --8<-- [end:via]

domain.init()
