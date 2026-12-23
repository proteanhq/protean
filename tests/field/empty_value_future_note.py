"""Elements in a module with postponed annotations, for the empty-value rule tests."""

from __future__ import annotations

import typing
from types import NoneType
from typing import ClassVar, Optional, Union

from protean import Aggregate, Entity, ValueObject
from protean.fields import field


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


class FutureQuotedOrder(Aggregate):
    lines: "list[FutureLine]"  # noqa: UP037


class FutureTypingOrder(Aggregate):
    lines: typing.List[FutureLine]  # noqa: UP006


class FutureTypingSetOrder(Aggregate):
    tags: typing.Set[FutureLine]  # noqa: UP006


class FutureTypingDictOrder(Aggregate):
    meta: typing.Dict[str, FutureLine]  # noqa: UP006


class FutureTypingMaybeOrder(Aggregate):
    lines: typing.Optional[typing.List[FutureLine]]  # noqa: UP006, UP045


class FutureQuotedMaybeOrder(Aggregate):
    lines: "list[FutureLine] | None"  # noqa: UP037
    picks: Optional["list[FutureLine]"]  # noqa: UP037, UP045
    kept: Optional["typing.List[FutureLine]"]  # noqa: UP006, UP037, UP045


class FutureNestedOrder(Aggregate):
    quoted_twice: "'list[FutureLine]'"  # noqa: UP037


class FutureNestedMaybeOrder(Aggregate):
    quoted: Optional["Optional['list[FutureLine]']"]  # noqa: UP037, UP045
    alias: Optional[typing.List[FutureLine]] | None  # noqa: PYI016, UP006, UP045
    optional: Optional[Optional[list[FutureLine]]]  # noqa: PYI016, UP045
    union: list[FutureLine] | None | None  # noqa: PYI016
    type_call: "list[FutureLine] | type(None)"  # noqa: UP037
    none_type: list[FutureLine] | NoneType


class FutureClassVarOrder(Aggregate):
    name: str
    seen: ClassVar[list[FutureLine]]


class FutureQuotedItemOrder(Aggregate):
    first: "FutureLine | None"  # noqa: UP037
    last: Optional["FutureLine"]  # noqa: UP037, UP045


class FutureQuotedLiftedOrder(Aggregate):
    lines: "list[FutureLine]" = field(default_factory=list)  # noqa: UP037
    picks: "list[FutureLine]" = field(min_length=0)  # noqa: UP037
    kept: "list[FutureLine] | None" = None  # noqa: UP037


class FutureQuotedBasket(Aggregate):
    items: "list[FutureQuotedItem]"  # noqa: UP037


class FutureQuotedItem(Entity, part_of=FutureQuotedBasket):
    sku: str


class FutureTypingBasket(Aggregate):
    items: typing.List[FutureTypingItem]  # noqa: UP006


class FutureTypingItem(Entity, part_of=FutureTypingBasket):
    sku: str


class FutureLinesMixin:
    lines: list[FutureLine]
    picks: Optional[list[FutureLine]]  # noqa: UP045
    spare: list[FutureLine] | None = None
    first: FutureLine | None


class FutureMixedOrder(FutureLinesMixin, Aggregate):
    pass


class FutureQuotedLinesMixin:
    quoted: "list[FutureLine]"  # noqa: UP037
    alias: typing.List[FutureLine]  # noqa: UP006
    inside: Optional["list[FutureLine]"]  # noqa: UP037, UP045


class FutureQuotedMixedOrder(FutureQuotedLinesMixin, Aggregate):
    pass


class FutureGroupsMixin:
    rows: list[FutureLine]
    by_sku: dict[str, FutureLine]
    unique: set[FutureLine] | None


class FutureGroups(Aggregate):
    rows: list[str] = field(min_length=0)
    by_sku: dict[str, str] = field(min_length=0)
    unique: set[str] = field(min_length=0)


class FutureMixedGroups(FutureGroupsMixin, FutureGroups):
    pass


class FutureItemMixin:
    line: FutureLine


class FutureItem(FutureItemMixin, Aggregate):
    pass


class FutureLine(ValueObject):
    sku: str
