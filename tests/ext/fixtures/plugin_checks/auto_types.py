"""Fixture: an ``auto()`` field with each annotation an identity type accepts."""

import uuid

from protean import Aggregate
from protean.fields import auto

type TextId = str


class Text(Aggregate):
    key: str = auto(identifier=True)


class Shared(Aggregate):
    key: TextId = auto(identifier=True)


class Number(Aggregate):
    key: int = auto(identifier=True)


class Unique(Aggregate):
    key: uuid.UUID = auto(identifier=True)


class Sequence(Aggregate):
    position: int = auto()


Text()
Shared()
Number()
Unique()
