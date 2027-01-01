"""Fixture: a parent that imports its child in the second branch of an ``if``."""

import sys

from protean import Aggregate
from protean.fields import field

if sys.platform == "plan9":
    from .money import Money as Part
else:
    from .branched_child import BranchedChild as Part


class BranchedParent(Aggregate):
    children: list[Part] = field(default_factory=list)
