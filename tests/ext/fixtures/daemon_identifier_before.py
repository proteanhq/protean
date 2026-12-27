"""Fixture: the module dmypy checks first, before the edit."""

from protean import Aggregate
from protean.fields import Identifier


class Order(Aggregate):
    pid: Identifier(identifier=True)


reveal_type(Order(pid="1").id)
