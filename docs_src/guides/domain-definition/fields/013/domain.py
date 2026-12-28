# --8<-- [start:aggregate]
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import computed, field

domain = Domain(name="Store")


class OrderItem(Entity, part_of="Order"):
    price: Decimal
    quantity: int


class Order(Aggregate):
    customer: str = field(max_length=100)
    items: list[OrderItem] = field(default_factory=list)

    @computed
    def total(self) -> Decimal:
        return sum((item.price * item.quantity for item in self.items), Decimal(0))


# --8<-- [end:aggregate]

domain.init()
