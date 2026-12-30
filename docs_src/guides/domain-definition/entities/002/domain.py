import decimal

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    line_items: list["ProductLineItem"] = field(default_factory=list)


# --8<-- [start:base_class]
from protean import Entity
from protean.utils.reflection import declared_fields


class BaseLineItem(Entity, abstract=True):
    quantity: int = field(min_value=1)
    unit_price: decimal.Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class ProductLineItem(BaseLineItem, Entity, part_of=Order):
    sku: str = field(max_length=64)


print(list(declared_fields(ProductLineItem)))
# ['quantity', 'unit_price', 'sku', 'id']
# --8<-- [end:base_class]

domain.init()
