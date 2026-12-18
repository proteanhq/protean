"""Elements in a module with postponed annotations, for the empty-value rule tests."""

from __future__ import annotations

from typing import Optional, Union

from protean import Aggregate, ValueObject


class FutureNote(Aggregate):
    body: str
    slots: list[str]


class FutureOrder(Aggregate):
    lines: list[FutureLine]


class FutureMaybeOrder(Aggregate):
    lines: list[FutureLine] | None
    picks: Optional[list[FutureLine]]  # noqa: UP045
    kept: Union[list[FutureLine], None]  # noqa: UP007
    first: FutureLine | None


class FutureLine(ValueObject):
    sku: str
