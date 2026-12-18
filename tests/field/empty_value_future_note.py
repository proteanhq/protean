"""Elements in a module with postponed annotations, for the empty-value rule tests."""

from __future__ import annotations

from protean import Aggregate, ValueObject


class FutureNote(Aggregate):
    body: str
    slots: list[str]


class FutureOrder(Aggregate):
    lines: list[FutureLine]


class FutureLine(ValueObject):
    sku: str
