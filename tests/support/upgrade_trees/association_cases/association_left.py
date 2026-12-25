# ruff: noqa: F401
import os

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


@d.value_object
class Address:
    street = String(max_length=50)


NAME = os.environ.get("LINK", "order_id")


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.entity(part_of="Order")
class Item:
    sku = String(max_length=5)


@d.aggregate
class Order:
    slot = "field"
