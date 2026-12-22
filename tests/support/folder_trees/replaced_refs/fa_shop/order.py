from protean import Aggregate, Entity
from protean.fields import HasMany, String


class Order(Aggregate):
    items = HasMany("LineItem")


class LineItem(Entity, part_of="Order"):
    sku = String()


class Order(Aggregate):  # noqa: F811
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):  # noqa: F811
    sku = String()
