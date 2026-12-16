"""Register a user through an application service with one use case.

Usage:
    with domain.domain_context():
        svc = UserApplicationServices()
        user_id = svc.register_user(email="john@example.com", name="John Doe")
"""

from protean import Aggregate, ApplicationService, Domain, current_domain, use_case
from protean.fields import Identifier, String

domain = Domain()


class User(Aggregate):
    """A registered user."""

    email: String(required=True)
    name: String(required=True)
    status: String(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")


class UserApplicationServices(ApplicationService, part_of=User):
    """Use cases that register users."""

    @use_case
    def register_user(self, email: str, name: str) -> Identifier:
        user = User(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.id


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        svc = UserApplicationServices()

        user_id = svc.register_user(email="john@example.com", name="John Doe")
        print(f"Registered user with ID: {user_id}")

        user = current_domain.repository_for(User).get(user_id)
        print(f"User: {user.name} ({user.email}), Status: {user.status}")
