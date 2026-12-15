from protean import Aggregate, Domain
from protean.fields import Decimal, HasMany, Integer, String

domain = Domain()


class Order(Aggregate):
    number: String(max_length=20)
    line_items = HasMany("ProductLineItem")


# --8<-- [start:base_class]
from protean import Entity
from protean.utils.reflection import declared_fields


class BaseLineItem(Entity, abstract=True):
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True)

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


class ProductLineItem(BaseLineItem, Entity, part_of=Order):
    sku: String(max_length=64, required=True)


print(list(declared_fields(ProductLineItem)))
# ['quantity', 'unit_price', 'sku', 'id']
# --8<-- [end:base_class]

domain.init()
