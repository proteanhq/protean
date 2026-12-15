"""A second ``Address`` value object in another module, held only by a projection."""

from protean import Projection, ValueObject
from protean.fields import Identifier, String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city = String()


class ShippingCard(Projection):
    customer_id = Identifier(identifier=True)
    address = ValueObjectField(Address)
