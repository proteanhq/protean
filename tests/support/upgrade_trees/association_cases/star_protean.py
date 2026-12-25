from protean import *
from protean.fields import *

d = Domain()


class Order(Aggregate):
    items = HasMany("Item")


class Item(Entity, part_of=Order):
    sku = String(max_length=5)
