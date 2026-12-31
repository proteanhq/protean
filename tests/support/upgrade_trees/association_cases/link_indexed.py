# ruff: noqa: F401
import typing
from typing import Annotated, ClassVar

from protean import Domain, Index
from protean.fields import (
    Auto,
    Custom,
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
FLAG = False
NAME = "ref"
type Code = str


@d.value_object(abstract=True)
class Mark:
    slot = "mark"


@d.value_object
class Badge(Mark):
    slot = "badge"


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.aggregate
class Order:
    slot = "items"


@d.entity(part_of=Order, indexes=[Index("oref")])
class Item:
    sku = String(max_length=5)
    slot = "link"


@d.entity(part_of=Item)
class Leaf:
    size: int
