"""Fixture: the module dmypy checks first, before the edit."""

from protean import Aggregate
from protean.fields import FieldSpec


class Order(Aggregate):
    pid: FieldSpec(str, identifier=True)


reveal_type(Order(pid="1").id)
