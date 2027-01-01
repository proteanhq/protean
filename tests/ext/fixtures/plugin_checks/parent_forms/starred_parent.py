"""Fixture: a parent that gets its base class and its child from star imports."""

from protean.fields import field

from .starred_names import *


class StarredParent(Aggregate):
    children: list[StarredChild] = field(default_factory=list)
