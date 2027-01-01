"""Fixture: an ``auto()`` field that a concrete class takes from an abstract one."""

from typing import Any

from protean import Aggregate
from protean.fields import auto


class Base(Aggregate, abstract=True):
    position: int = auto()


class Middle(Base, abstract=True): ...


class First(Middle): ...


class Second(First): ...


class Redeclared(Base):
    position: int = auto()


class Ratio(Aggregate, abstract=True):
    ratio: float = auto()


class Maybe(Aggregate):
    code: str | None = auto()


class Untyped(Aggregate):
    code: Any = auto()


# The report on ``Ratio`` covers its subclasses.
class Measure(Ratio): ...
