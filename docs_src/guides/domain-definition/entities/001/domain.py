from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Integer, String

domain = Domain()


# --8<-- [start:indexes]
from protean import Index


class Order(Aggregate):
    number: String(max_length=20)
    line_items = HasMany("LineItem")


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku = String(max_length=64)
    quantity = Integer()


# --8<-- [end:indexes]

domain.init()
