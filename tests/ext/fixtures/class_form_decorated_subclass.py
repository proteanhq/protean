"""Fixture: a decorated class that extends its Protean base directly."""

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain()


@domain.value_object
class Address(ValueObject):
    city: str = field(max_length=50)
    note: str | None = None


Address(city="Paris")
Address()
