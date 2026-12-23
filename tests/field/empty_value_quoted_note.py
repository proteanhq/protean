"""Elements with quoted annotations, for the empty-value rule tests.

The module has no ``from __future__ import annotations``, so Python stores each
annotation without a second level of quotes.
"""

import typing

from protean import Aggregate, ValueObject


class QuotedNote(Aggregate):
    lines: "typing.List[QuotedLine]"  # noqa: UP006


class QuotedMaybeNote(Aggregate):
    lines: typing.Optional["typing.List[QuotedLine]"]  # noqa: UP006


class QuotedLine(ValueObject):
    sku: str
