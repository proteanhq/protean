"""Fixture: constructor keywords that the plugin leaves optional."""

from protean import Aggregate, ValueObject
from protean.fields import String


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
