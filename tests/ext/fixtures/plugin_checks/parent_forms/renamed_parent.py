"""Fixture: a parent that imports its base class and its child under other names."""

from protean import Aggregate as Root
from protean.fields import field

from .renamed_child import RenamedChild as Part


class RenamedParent(Root):
    children: list[Part] = field(default_factory=list)
