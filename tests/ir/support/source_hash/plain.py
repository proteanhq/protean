"""The callables whose source the source-hash tests read."""

import functools

# fmt: off
POSITIVE_AND_SMALL = [lambda v: v > 0, lambda v: v < 10]
NESTED = [lambda x: lambda y: y + x]
TWO_LINES = [lambda value: value
             > 0]
LABEL, NOT_ACCENT = "café", lambda v: v != "é"
# fmt: on


def is_even(value):
    return value % 2 == 0


def is_short(value, limit):
    """Raise when the value is longer than the limit."""
    return len(value) <= limit


SHORT = functools.partial(is_short, limit=5)


class LengthBetween:
    def __init__(self, low, high):
        self.low = low
        self.high = high

    def __call__(self, value):
        return self.low <= len(value) <= self.high


class Strict(LengthBetween):
    pass


class Holder:
    def is_even(value):
        return value % 2 == 0

    def query(self):
        sql = """select *
from orders"""
        return sql


class Checked:
    def __call__(self, value):
        return value > 0
