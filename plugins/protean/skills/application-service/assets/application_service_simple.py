"""Register a user through an application service with one use case.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        svc = UserApplicationServices()
        user_id = svc.register_user(email="john@example.com", name="John Doe")
"""

from protean import Domain, current_domain, use_case
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class User:
    """A registered user."""

    email: String(required=True)
    name: String(required=True)
    status: String(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")


@domain.application_service(part_of=User)
class UserApplicationServices:
    """Use cases that register users."""

    @use_case
    def register_user(self, email: str, name: str) -> Identifier:
        user = User(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.id


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        svc = UserApplicationServices()

        user_id = svc.register_user(email="john@example.com", name="John Doe")
        print(f"Registered user with ID: {user_id}")

        user = current_domain.repository_for(User).get(user_id)
        print(f"User: {user.name} ({user.email}), Status: {user.status}")
