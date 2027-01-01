"""Fixture: a parent that imports its child inside a ``try``."""

from protean import Aggregate
from protean.fields import field

try:
    from .guarded_child import GuardedChild
except ImportError as error:
    raise RuntimeError("The child module is missing") from error


class GuardedParent(Aggregate):
    children: list[GuardedChild] = field(default_factory=list)
