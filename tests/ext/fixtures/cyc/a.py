"""Fixture: mypy defers ``A`` when it checks ``cyc.b`` first, because the two modules import each other."""

from cyc.b import field

from protean import Aggregate
from protean.fields import FieldSpec


class A(Aggregate):
    pid: FieldSpec(str, identifier=True)
    s: str = field(default="x")


A(id="y")  # passes id
