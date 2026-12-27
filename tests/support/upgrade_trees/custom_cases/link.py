# ruff: noqa: F401
from uuid import UUID as ID

import tokens
from pydantic import PlainValidator
from tokens import ExternalToken

from protean import Domain
from protean.fields import Custom, HasMany, Reference, String

d = Domain(name="shop")


class Color:
    pass


@d.aggregate
class Order:
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    slot = "link"
    sku = String(max_length=20)
