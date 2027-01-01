"""Fixture: a parent whose base class holds the child."""

from .inherited_base import InheritedBase


class InheritedParent(InheritedBase):
    name: str = ""
