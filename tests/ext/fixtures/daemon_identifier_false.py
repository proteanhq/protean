"""Fixture: the module dmypy checks second, after the edit."""

from protean import Aggregate
from protean.fields import Identifier


class Order(Aggregate):
    pid: Identifier(identifier=False)


reveal_type(Order(pid="1").id)
