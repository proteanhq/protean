"""An ``Address`` value object that only a projection holds."""

from protean import Projection, ValueObject
from protean.fields import Identifier, String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street = String()


class BillingCard(Projection):
    customer_id = Identifier(identifier=True)
    address = ValueObjectField(Address)
