"""Fixture: mypy defers ``A``, because this module and ``cyc.b`` import each other."""

from cyc.b import field

from protean import Aggregate
from protean.fields import Identifier


class A(Aggregate):
    pid: Identifier(identifier=True)
    s: str = field(default="x")


A(id="y")  # passes id
