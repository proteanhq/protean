"""An aggregate in a module with postponed annotations, for the empty-value rule tests."""

from __future__ import annotations

from protean import Aggregate


class FutureNote(Aggregate):
    body: str
    slots: list[str]
