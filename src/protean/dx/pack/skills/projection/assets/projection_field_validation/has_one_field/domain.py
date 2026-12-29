"""Reject an entity as a projection field with an IncorrectUsageError.

The projection class raises when Python creates it, so the domain registers
no projection.

Usage:
    python domain.py
"""

from protean import Aggregate, Domain, Entity, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import field

domain = Domain()


class User(Aggregate):
    """A person with an account."""

    name: str = field(max_length=100)


class Role(Entity, part_of=User):
    """A role held by a user."""

    name: str = field(max_length=50)


try:

    class UserRoleView(Projection):
        user_id: str = field(identifier=True, max_length=36)
        role: Role | None = None

except IncorrectUsageError as exc:
    error = str(exc.args[0])


domain.init()


if __name__ == "__main__":
    print(f"Entity restriction: {error}")
    assert "A projection holds no entity or aggregate" in error
    assert "names the entity `Role`" in error
