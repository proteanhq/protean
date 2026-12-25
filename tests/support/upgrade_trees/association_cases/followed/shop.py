# ruff: noqa: F401
import functools
from decimal import Decimal

slot = "imported"
from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()
LOCAL = String(identifier=True, max_length=5)
Local = String


@d.aggregate
class Order:
    slot = "code"
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)


@d.aggregate
class Invoice:
    order = Reference(Order)
