"""Fixture: a parent that writes its optional child as a ``Union``."""

from typing import Union

from protean import Aggregate

from .united_child import UnitedChild


class UnitedParent(Aggregate):
    child: Union[UnitedChild, None] = None  # noqa: UP007
