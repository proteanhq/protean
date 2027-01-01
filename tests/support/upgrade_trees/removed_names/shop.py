"""One use of each form that ADR-0050 removes from Protean's public names."""

import enum

from protean import Aggregate, Entity, Event, ValueObject, value_object_from_entity
from protean.fields import (
    Auto,
    Boolean,
    Custom,
    Date,
    DateTime,
    Decimal,
    Dict,
    Field,  # noqa: F401
    FieldBase,  # noqa: F401
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Reference,
    Status,
    String,
    Text,
    ValueObjectFromEntity,
)
from protean.fields import ValueObject as ValueObjectField


class Stage(enum.Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Coupon:
    def __init__(self, code: str) -> None:
        self.code = code


class Address(ValueObject):
    city: str


class Item(Entity, part_of="Order"):
    order = Reference("Order")
    quantity = Integer()


class Receipt(Entity, part_of="Order"):
    number = String(max_length=50)


class Order(Aggregate):
    number = Identifier(identifier=True)
    serial = Auto()
    note = Text()
    weight = Float()
    total = Decimal()
    paid = Boolean()
    due = Date()
    placed_at = DateTime()
    tags = List(content_type=str)
    extra = Dict()
    stage = Status(
        Stage, default=Stage.DRAFT, transitions={Stage.DRAFT: [Stage.PLACED]}
    )
    coupon = Custom(Coupon)
    items = HasMany(Item)
    receipt = HasOne("Receipt")
    billing_address = ValueObjectField(Address)
    shipping_address: Address | None = None


class ItemAdded(Event, part_of=Order):
    item = ValueObjectFromEntity(Item)


ItemPayload = value_object_from_entity(Item)


def change(order: Order) -> str:
    order.add_items(Item(quantity=1))
    order.remove_items(order.items[0])
    order.get_one_from_items(quantity=1)
    order.filter_items(quantity=1)
    return order.shipping_address_city
