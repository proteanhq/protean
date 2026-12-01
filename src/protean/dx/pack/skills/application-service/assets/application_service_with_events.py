"""Raise domain events from an aggregate that an application service changes.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        svc = UserApplicationServices()
        user_id = svc.register_user(email="john@example.com", name="John Doe")
        svc.activate_user(user_id=user_id)
"""

from protean import Domain, current_domain, use_case
from protean.fields import Identifier, String

domain = Domain()


@domain.event(part_of="User")
class UserRegistered:
    """A new user registered."""

    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


@domain.event(part_of="User")
class UserActivated:
    """A user account was activated."""

    user_id: Identifier(required=True)


@domain.aggregate
class User:
    """A registered user, inactive until activated."""

    email: String(required=True)
    name: String(required=True)
    status: String(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(
            UserRegistered(
                user_id=user.id,
                email=user.email,
                name=user.name,
            )
        )
        return user

    def activate(self):
        self.status = "ACTIVE"
        self.raise_(UserActivated(user_id=self.id))


@domain.application_service(part_of=User)
class UserApplicationServices:
    """Use cases that register and activate users."""

    @use_case
    def register_user(self, email: str, name: str) -> Identifier:
        user = User.register(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.id

    @use_case
    def activate_user(self, user_id: Identifier) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        svc = UserApplicationServices()

        user_id = svc.register_user(email="john@example.com", name="John Doe")
        print(f"Registered user: {user_id}")

        svc.activate_user(user_id=user_id)
        user = current_domain.repository_for(User).get(user_id)
        print(f"User status: {user.status}")
