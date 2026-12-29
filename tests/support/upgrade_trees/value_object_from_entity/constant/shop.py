from protean import Domain
from protean.fields import HasMany, Integer

LIMIT = 3
domain = Domain(name="shop")


@domain.aggregate
class Order:
    items = HasMany("Item")


@domain.entity(part_of=Order)
class Item:
    size = Integer(default=LIMIT)
