"""Reject an aggregate as a projection field with an IncorrectUsageError.

The projection class raises when Python creates it, so the domain registers
no projection.

Usage:
    python domain.py
"""

from protean import Aggregate, Domain, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import field

domain = Domain()


class Role(Aggregate):
    """A role a user can hold."""

    name: str = field(max_length=50)


try:

    class UserRoleView(Projection):
        user_id: str = field(identifier=True, max_length=36)
        role: Role | None = None

except IncorrectUsageError as exc:
    error = str(exc.args[0])


domain.init()


if __name__ == "__main__":
    print(f"Aggregate restriction: {error}")
    assert "A projection holds no entity or aggregate" in error
    assert "names the aggregate `Role`" in error
