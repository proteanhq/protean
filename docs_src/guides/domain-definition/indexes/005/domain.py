from protean import Aggregate, Domain, Entity, Index
from protean.fields import HasMany, Integer, String

domain = Domain(name="Ordering")


# --8<-- [start:entity]
class Order(Aggregate):
    customer_id = String(max_length=64)
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku = String(max_length=64)
    quantity = Integer()


# --8<-- [end:entity]

domain.init()
