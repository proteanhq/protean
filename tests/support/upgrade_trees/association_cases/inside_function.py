from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()


def build():
    @d.entity(part_of="Order")
    class Item:
        order = Reference("Order")
        sku = String(max_length=5)

    @d.aggregate
    class Order:
        items = HasMany(Item)

    return Order
