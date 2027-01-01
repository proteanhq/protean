"""Fixture: a parent that imports ``List`` under another name."""

from typing import List as Children  # noqa: UP035

from protean import Aggregate
from protean.fields import field

from .contained_child import ContainedChild


class ContainedParent(Aggregate):
    children: Children[ContainedChild] = field(default_factory=list)  # noqa: UP006
