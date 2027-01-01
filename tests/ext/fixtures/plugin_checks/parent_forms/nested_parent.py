"""Fixture: a parent that reaches its child through the module."""

from protean import Entity
from protean.fields import field

from . import nested_child

if True:

    class NestedParent(Entity):
        children: list[nested_child.NestedChild] = field(default_factory=list)
