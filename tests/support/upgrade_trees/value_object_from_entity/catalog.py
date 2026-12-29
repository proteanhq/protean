"""An entity with scalar, collection and child fields, some of which use names from other modules."""

import datetime

from kinds import LIMIT, Size

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Decimal,
    Dict,
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Reference,
    String,
    Text,
)
from protean.fields import ValueObject as Embedded

d = Domain(name="shop")


def tomorrow() -> datetime.date:
    return datetime.date.today() + datetime.timedelta(days=1)


class Price(ValueObject, domain=d):
    amount = Float(required=True)


class Product(Aggregate, domain=d):
    lines = HasMany("LineItem")


class LineItem(Entity, domain=d, part_of=Product):
    number = Identifier(identifier=True)
    code = Auto()
    supplier = Identifier()
    sku = String(max_length=20, required=True, unique=True)
    name = String(max_length=LIMIT, required=True, description="The label")
    note = Text()
    size = String(choices=Size)
    grade = String(max_length=1, choices=["a", "b"], default="a")
    quantity = Integer(default=1, min_value=1, max_value=9)
    weight = Float()
    cost = Decimal(precision=8, scale=2)
    ready = Boolean(default=False)
    due = Date(default=tomorrow)
    made = DateTime(auto_now_add=True)
    seen = DateTime()
    tags = List(content_type=str)
    extra = Dict()
    price = Embedded(Price)
    parts = HasMany("Part")
    label = HasOne("Label")
    product = Reference(Product)
    _secret = String()


class Part(Entity, domain=d, part_of=LineItem):
    count = Integer(required=True)
    screws = HasMany("Screw")


class Screw(Entity, domain=d, part_of=Part):
    code = Auto()
    length = Integer()


class Label(Entity, domain=d, part_of=LineItem):
    text = String(max_length=5)
