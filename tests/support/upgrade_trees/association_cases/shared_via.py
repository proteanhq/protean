# ruff: noqa: F401
from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate
class Order:
    slot = "order"


@d.aggregate
class Cart:
    slot = "cart"


@d.entity(part_of=Order)
class Fee:
    ref = String(max_length=5)
