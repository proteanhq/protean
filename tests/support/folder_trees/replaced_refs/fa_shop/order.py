from protean import Aggregate, Entity
from protean.fields.association import _HasMany


class Order(Aggregate):
    items = _HasMany("LineItem")


class LineItem(Entity, part_of="Order"):
    sku: str | None = None


class Order(Aggregate):  # noqa: F811
    items = _HasMany("LineItem")


class LineItem(Entity, part_of=Order):  # noqa: F811
    sku: str | None = None
