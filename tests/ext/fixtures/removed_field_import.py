"""Fixture: imports of the removed field functions and classes.

A line that ends in ``# E`` is one a type checker must report.
"""

from protean.fields import field

name: str = field(max_length=50)


def removed_function() -> object:
    from protean.fields import String  # E

    return String


def removed_association() -> object:
    from protean.fields import HasMany  # E

    return HasMany


def removed_base_class() -> object:
    from protean.fields import Field  # E

    return Field
