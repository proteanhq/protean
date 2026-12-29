from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Catalogue")


# --8<-- [start:aggregate]
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    sku: str = field(identifier=True, max_length=20)
    reviews: list["Review"] = field(via="reviewed_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)
    rating: int | None = field(min_value=1, max_value=5, default=None)


# --8<-- [end:aggregate]

domain.init()
