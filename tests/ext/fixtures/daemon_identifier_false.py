"""Fixture: the module dmypy checks second, after the edit."""

from protean import Aggregate
from protean.fields import FieldSpec


class Order(Aggregate):
    pid: FieldSpec(str, identifier=False)


reveal_type(Order(pid="1").id)
