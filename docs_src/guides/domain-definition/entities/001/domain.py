from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, field

domain = Domain()


# --8<-- [start:indexes]
from protean import Index


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    line_items = HasMany("LineItem")


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku: str | None = field(max_length=64, default=None)
    quantity: int | None = None


# --8<-- [end:indexes]

domain.init()
