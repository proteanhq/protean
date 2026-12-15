from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import Auto, Float, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="SmallAggregatesSnapshot")


# --8<-- [start:snapshot]
class CustomerSnapshot(ValueObject):
    customer_id: String(required=True)
    name: String(required=True)
    email: String(required=True)


class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer = ValueObjectField(CustomerSnapshot)  # Snapshot, not the live aggregate
    items = HasMany("OrderItem")
    status: String(default="pending")
    total: Float(default=0.0)


# --8<-- [end:snapshot]


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


domain.init()
