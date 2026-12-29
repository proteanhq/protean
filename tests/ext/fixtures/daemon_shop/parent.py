"""Fixture: the parent before the edit, where a call must pass ``number``."""

from protean import ValueObject


class Seat(ValueObject):
    number: int
    row: int = 1
