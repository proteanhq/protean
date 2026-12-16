"""Reject a projection with no identifier field when the domain initializes.

Python creates the class with no error. `domain.init()` builds the projection
and raises an IncorrectUsageError.

Usage:
    python domain.py
"""

from protean import Domain, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import String

domain = Domain()


class NameView(Projection):
    first_name: String(max_length=50, required=True)


try:
    domain.init()
except IncorrectUsageError as exc:
    error = str(exc.args[0])


if __name__ == "__main__":
    print(f"Missing identifier: {error}")
    assert "needs to have at least one identifier" in error
