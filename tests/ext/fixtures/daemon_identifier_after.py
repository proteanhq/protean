"""Fixture: the module dmypy checks second, after the edit."""

from protean import Aggregate


class Order(Aggregate):
    pid: str | None = None


reveal_type(Order(pid="1").id)
