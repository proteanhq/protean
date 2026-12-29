"""Fixture: the parent after the edit, where a call must pass ``row``."""

from protean import ValueObject


class Seat(ValueObject):
    number: int = 1
    row: int
