"""An ``Address`` value object that names an unknown class, and an ``Outer`` that embeds it by name."""

from protean import ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city = String()
    geo = ValueObjectField("Unknown")


class Outer(ValueObject):
    address = ValueObjectField("Address")
