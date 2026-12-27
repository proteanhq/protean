from protean import Domain
from protean.fields import HasMany, Reference

d = Domain()


class First:
    order = Reference("Order")


class Second(First):
    pass


@d.aggregate
class Order:
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item(Second):
    pass
