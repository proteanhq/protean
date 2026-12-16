"""Reject a Reference field in a projection with an IncorrectUsageError.

The projection class raises when Python creates it, so the domain registers
no element.

Usage:
    python domain.py
"""

from protean import Domain, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, Reference

domain = Domain()

try:

    class UserRoleView(Projection):
        user_id: Identifier(identifier=True)
        role = Reference("Role")

except IncorrectUsageError as exc:
    error = str(exc.args[0])


domain.init()


if __name__ == "__main__":
    print(f"Reference restriction: {error}")
    assert "Projections can only contain basic field types" in error
    assert "Reference" in error
