"""Conversions through a class that overrides ``from_value_object`` or ``to_dict``."""

from protean import Aggregate, CommandHandler, Entity, ValueObject


class Order(Aggregate):
    note: str | None = None


class PlainItem(Entity, part_of=Order):
    sku: str
    price: int


class PricedItem(Entity, part_of=Order):
    sku: str
    price: int

    @classmethod
    def from_value_object(cls, vo):
        return cls(sku=vo.sku, price=1)


class InheritsThePrice(PricedItem, part_of=Order):
    pass


class ItemPayload(ValueObject):
    sku: str


class PricedPayload(ValueObject):
    sku: str

    def to_dict(self):
        return {**super().to_dict(), "price": 1}


class ToThePlainItem(CommandHandler, part_of=Order):
    def place(self):
        return PlainItem.from_value_object(ItemPayload(sku="A-1"))


class ToTheOverride(CommandHandler, part_of=Order):
    def place(self):
        return PricedItem.from_value_object(ItemPayload(sku="A-1"))


class ToTheInheritedOverride(CommandHandler, part_of=Order):
    def place(self):
        return InheritsThePrice.from_value_object(ItemPayload(sku="A-1"))


class FromTheOverride(CommandHandler, part_of=Order):
    def place(self):
        return PlainItem.from_value_object(PricedPayload(sku="A-1"))
