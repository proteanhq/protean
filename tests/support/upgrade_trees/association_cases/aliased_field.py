# ruff: noqa: F401, F821
from elsewhere import make

from protean import Domain
from protean.fields import HasMany, Reference, field

d = Domain()
slot = "field"


@d.aggregate
class Order:
    id: str = field(identifier=True, max_length=36)
    items: list["Item"] = ITEMS


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)
