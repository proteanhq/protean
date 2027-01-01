"""Fixture: constructor keywords that the plugin leaves optional."""

from protean import Aggregate, ValueObject
from protean.fields import FieldSpec


class CallInAnnotation(Aggregate):
    note: FieldSpec(str, required=True)
    size: int


CallInAnnotation(size=1)
CallInAnnotation()


class Redeclared(ValueObject):
    name: str
    name = "a"  # noqa: PIE794


Redeclared()
