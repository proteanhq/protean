"""Model a user account as an event-sourced aggregate.

Usage:
    from es_aggregate_basic.domain import User, domain

    with domain.domain_context():
        user = User.register(user_id="U-001", name="Alice", email="alice@example.com")
        user.activate()
"""

from protean import Aggregate, Domain, Event
from protean.core.aggregate import apply
from protean.fields import Identifier, String

domain = Domain()


class UserRegistered(Event, part_of="User"):
    """A user was registered."""

    user_id: Identifier(required=True)
    name: String(required=True, max_length=100)
    email: String(required=True, max_length=255)


class UserActivated(Event, part_of="User"):
    """A user account was activated."""

    user_id: Identifier(required=True)


class UserDeactivated(Event, part_of="User"):
    """A user account was deactivated."""

    user_id: Identifier(required=True)
    reason: String(max_length=500)


class UserNameChanged(Event, part_of="User"):
    """A user changed their name."""

    user_id: Identifier(required=True)
    name: String(required=True, max_length=100)


class User(Aggregate, event_sourced=True):
    """A person with an account in the system."""

    user_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    email: String(required=True, max_length=255)
    status: String(
        max_length=20,
        choices=["INACTIVE", "ACTIVE", "DEACTIVATED"],
        default="INACTIVE",
    )

    @classmethod
    def register(cls, user_id, name, email):
        user = cls(user_id=user_id, name=name, email=email)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def activate(self):
        if self.status == "ACTIVE":
            raise ValueError("User is already active")
        self.raise_(UserActivated(user_id=self.user_id))

    def deactivate(self, reason=""):
        if self.status == "DEACTIVATED":
            raise ValueError("User is already deactivated")
        self.raise_(UserDeactivated(user_id=self.user_id, reason=reason))

    def change_name(self, new_name):
        if not new_name or not new_name.strip():
            raise ValueError("Name cannot be empty")
        self.raise_(UserNameChanged(user_id=self.user_id, name=new_name))

    @apply
    def registered(self, event: UserRegistered):
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email
        self.status = "INACTIVE"

    @apply
    def activated(self, event: UserActivated):
        self.status = "ACTIVE"

    @apply
    def deactivated(self, event: UserDeactivated):
        self.status = "DEACTIVATED"

    @apply
    def name_changed(self, event: UserNameChanged):
        self.name = event.name


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        user = User.register(
            user_id="U-001", name="Alice Smith", email="alice@example.com"
        )
        print(f"Created: {user.name}, status={user.status}")
        print(f"Events so far: {len(user._events)}")

        user.activate()
        print(f"After activate: status={user.status}")

        user.change_name("Alice Johnson")
        print(f"After name change: name={user.name}")

        reconstructed = User.from_events(user._events)
        print(
            f"\nReconstructed: name={reconstructed.name}, status={reconstructed.status}"
        )
        print(f"Versions match: {user._version == reconstructed._version}")
