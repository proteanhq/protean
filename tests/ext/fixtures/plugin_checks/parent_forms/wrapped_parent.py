"""Fixture: a parent whose annotation stands on several lines."""

from typing import Annotated

from protean import Aggregate
from protean.fields import field

from .wrapped_child import WrappedChild


class WrappedParent(Aggregate):
    children: Annotated[
        list[WrappedChild],
        "the parts",
    ] = field(default_factory=list)
