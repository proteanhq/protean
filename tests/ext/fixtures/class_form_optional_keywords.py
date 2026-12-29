"""Fixture: constructor keywords that the plugin leaves optional."""

from protean import Aggregate, Domain, ValueObject
from protean.fields import String, field

domain = Domain()


@domain.aggregate
class Order:
    name: str


@domain.aggregate
class Audited(Order):
    note: str = field(max_length=5)


class Sized(Order):
    size: int


Order()
Audited()
Sized()


class OldForm(Aggregate):
    name: str = String(required=True)
    note = String(required=True)
    size: int


OldForm(size=1)
OldForm()


class Plain(Aggregate):
    name: str


class OldFormOverride(Plain):
    name: str = String(required=True)


OldFormOverride()


class Redeclared(ValueObject):
    name: str
    name = "a"  # noqa: PIE794


Redeclared()
