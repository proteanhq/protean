import pytest

from protean import Aggregate, Event, apply
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import Identifier, String
from protean.ir.diagnostics import DiagnosticCode


class UserRegistered(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(max_length=50, required=True)
    email: String(required=True)


class UserActivated(Event, part_of="User"):
    user_id: Identifier(required=True)


class UserRenamed(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class UserArchived(Event):
    user_id: Identifier(required=True)


class User(Aggregate, event_sourced=True):
    user_id: Identifier(identifier=True)
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=["ACTIVE", "INACTIVE", "ARCHIVED"])

    @classmethod
    def register(cls, user_id, name, email):
        user = cls(user_id=user_id, name=name, email=email)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def activate(self):
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name):
        self.raise_(UserRenamed(user_id=self.user_id, name=name))

    @apply
    def on_registered(self, event: UserRegistered) -> None:
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email

    @apply
    def on_activated(self, event: UserActivated) -> None:
        self.status = "ACTIVE"

    @apply
    def on_renamed(self, event: UserRenamed) -> None:
        self.name = event.name


class User2(Aggregate, event_sourced=True):
    user_id: Identifier(identifier=True)
    name: String(max_length=50)


class UserUnknownEvent(Event, part_of=User2):
    user_id: Identifier(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserActivated)
    test_domain.register(UserRenamed)
    test_domain.init(traverse=False)


def test_an_unassociated_event_throws_error(test_domain):
    user = User.register(user_id="1", name="<NAME>", email="<EMAIL>")
    with pytest.raises(IncorrectUsageError) as exc:
        user.raise_(UserArchived(user_id=user.user_id))

    assert "`UserArchived` is not registered in a domain" in exc.value.args[0]
    assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED


def test_that_event_associated_with_another_aggregate_throws_error(test_domain):
    test_domain.register(User2)
    test_domain.register(UserUnknownEvent)
    test_domain.init(traverse=False)

    user = User.register(user_id="1", name="<NAME>", email="<EMAIL>")
    with pytest.raises(ConfigurationError) as exc:
        user.raise_(UserUnknownEvent(user_id=user.user_id))

    assert exc.value.args[0] == (
        "Event `UserUnknownEvent` is not associated with aggregate `User`"
    )
