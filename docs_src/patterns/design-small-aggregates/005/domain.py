from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import Auto, Float, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="SmallAggregatesValueObjects")


# --8<-- [start:value_objects]
class Money(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, required=True)


class ShippingAddress(ValueObject):
    street: String(required=True)
    city: String(required=True)
    state: String(required=True)
    postal_code: String(required=True)
    country: String(required=True)


class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")
    total = ValueObjectField(Money)
    shipping_address = ValueObjectField(ShippingAddress)  # Snapshot at order time


# --8<-- [end:value_objects]


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


domain.init()
