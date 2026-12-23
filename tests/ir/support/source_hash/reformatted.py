"""The callables of ``plain`` with other comments, spacing, quotes and docstrings."""


def is_even(value):
    """Return whether the value is even."""
    # Zero counts as even.
    return (value % 2) == 0


# fmt: off
def is_short( value,limit ):
    return len( value )<=limit
# fmt: on


class Checked:
    """Accept a positive value."""

    def __call__(self, value):
        return value > 0
