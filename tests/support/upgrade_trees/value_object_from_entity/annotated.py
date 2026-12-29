"""An entity that already has the annotation form."""

import datetime

from protean import Aggregate, Command, Domain, Entity
from protean.fields import ValueObjectFromEntity, auto, computed, field, timestamp

d = Domain(name="shop")


class Order(Aggregate, domain=d):
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, domain=d, part_of=Order):
    number: str = auto(identifier=True)
    code: str = auto()
    sku: str = field(max_length=20, unique=True, description="The code")
    quantity: int = field(default=1, min_value=1, frozen=True)
    note: "str | None" = None
    made: datetime.datetime = timestamp(on="create")
    boxes: list["Box"] = field(default_factory=list)
    lid: "Lid | None" = None

    @computed
    def total(self) -> int:
        return self.quantity * 2


class Box(Entity, domain=d, part_of=OrderItem):
    size: int = 1


class Lid(Entity, domain=d, part_of=OrderItem):
    size: int = 2


class PlaceOrder(Command, domain=d, part_of=Order):
    item = ValueObjectFromEntity(OrderItem)
