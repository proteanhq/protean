"""Value objects that a handler converts to several entities."""

from protean import Aggregate, CommandHandler, Entity, ValueObject
from protean.fields.association import _Reference


class Order(Aggregate):
    note: str | None = None


class Item(Entity, part_of=Order):
    sku: str
    quantity: int


class Parcel(Entity, part_of=Order):
    sku: str
    weight: int


class Sticker(Entity, part_of=Parcel):
    """Its link to ``Parcel`` is skipped, and its link to ``Order`` is reported."""

    sku: str
    parcel = _Reference(Parcel)
    order = _Reference(Order)


class ItemPayload(ValueObject):
    sku: str


class OtherPayload(ValueObject):
    sku: str


class OwnedPayload(ValueObject, part_of=Order):
    sku: str


class Handler(CommandHandler, part_of=Order):
    def place(self):
        return (
            Item.from_value_object(ItemPayload(sku="A-1")),
            Item.from_value_object(OtherPayload(sku="A-1")),
            Parcel.from_value_object(ItemPayload(sku="A-1")),
            Sticker.from_value_object(ItemPayload(sku="A-1")),
        )


class OneItemHandler(CommandHandler, part_of=Order):
    def place(self):
        return Item.from_value_object(ItemPayload(sku="A-1"))


class OwnedPayloadHandler(CommandHandler, part_of=Order):
    def place(self):
        return Item.from_value_object(OwnedPayload(sku="A-1"))
