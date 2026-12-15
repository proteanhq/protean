"""Only a projection holds ``ShippingAddress``, which holds a ``Geo`` value object."""

from protean import Projection, ValueObject
from protean.fields import Float, Identifier, String
from protean.fields import ValueObject as ValueObjectField


class Geo(ValueObject):
    lat = Float()


class ShippingAddress(ValueObject):
    city = String()
    geo = ValueObjectField(Geo)


class CustomerCard(Projection):
    customer_id = Identifier(identifier=True)
    address = ValueObjectField(ShippingAddress)
