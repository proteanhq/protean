"""The callables of ``plain`` with an edited body."""


def is_even(value):
    return value % 2 == 1


def is_short(value, limit):
    return len(value) < limit


# fmt: off
TWO_LINES = [lambda value: value
             > 1]
# fmt: on
