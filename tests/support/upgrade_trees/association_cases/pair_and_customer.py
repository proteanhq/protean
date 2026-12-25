# ruff: noqa: F401
from protean import Domain
from protean.fields import (
    Auto,
    DateTime,
    Dict,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Reference,
    String,
    Text,
    ValueObject,
)

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.aggregate
class Order:
    slot = "items"


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
    slot = "link"
