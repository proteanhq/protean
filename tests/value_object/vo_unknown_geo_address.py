"""An ``Address`` value object that names an unknown class, and an ``Outer`` that embeds it by name."""

from protean import ValueObject
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city: str | None = None
    geo = ValueObjectField("Unknown")


class Outer(ValueObject):
    address = ValueObjectField("Address")
