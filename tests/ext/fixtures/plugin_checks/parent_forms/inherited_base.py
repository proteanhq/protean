"""Fixture: an abstract parent that holds a child."""

from protean import Aggregate
from protean.fields import field

from .inherited_child import InheritedChild


class InheritedBase(Aggregate, abstract=True):
    children: list[InheritedChild] = field(default_factory=list)
