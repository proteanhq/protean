"""Fixture: a parent that gives its base class and its child other names."""

from protean import Aggregate
from protean.fields import field

from .aliased_child import AliasedChild

Root = Aggregate
Part = AliasedChild


class AliasedParent(Root):
    children: list[Part] = field(default_factory=list)
