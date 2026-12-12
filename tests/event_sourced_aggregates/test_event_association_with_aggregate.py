from enum import Enum

import pytest

from protean.core.aggregate import BaseAggregate, apply
from protean.core.event import BaseEvent
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.ir.diagnostics import DiagnosticCode


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class UserRegistered(BaseEvent):
    user_id: Identifier(required=True)
    name: String(max_length=50, required=True)
    email: String(required=True)


class UserActivated(BaseEvent):
    user_id: Identifier(required=True)


class UserRenamed(BaseEvent):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class UserArchived(BaseEvent):
    user_id: Identifier(required=True)


class User(BaseAggregate):
    user_id: Identifier(identifier=True)
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=UserStatus)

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
    def registered(self, _: UserRegistered):
        self.status = UserStatus.INACTIVE.value

    @apply
    def activated(self, _: UserActivated):
        self.status = UserStatus.ACTIVE.value

    @apply
    def renamed(self, event: UserRenamed):
        self.name = event.name


class Email(BaseAggregate):
    email_id: Identifier(identifier=True)

    @apply
    def registered(self, _: UserRegistered):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(UserActivated, part_of=User)
    test_domain.register(UserRenamed, part_of=User)
    test_domain.register(Email, event_sourced=True)


@pytest.mark.eventstore
def test_that_event_is_associated_with_aggregate():
    assert UserRegistered.meta_.part_of == User
    assert UserActivated.meta_.part_of == User
    assert UserRenamed.meta_.part_of == User


@pytest.mark.eventstore
def test_that_trying_to_associate_an_event_with_multiple_aggregates_throws_an_error(
    test_domain,
):
    test_domain.register(Email, event_sourced=True)
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "Events are associated with multiple event sourced aggregates: "
        "tests.event_sourced_aggregates.test_event_association_with_aggregate.UserRegistered"
    )


@pytest.mark.eventstore
def test_an_unassociated_event_throws_error(test_domain):
    # Build the user directly: `User.register` raises `UserRegistered`, which
    # needs `Domain.init()`, and the fixture's second event-sourced aggregate
    # makes `init()` fail in this module.
    user = User(user_id="1", name="<NAME>", email="<EMAIL>")
    with pytest.raises(IncorrectUsageError) as exc:
        user.raise_(UserArchived(user_id=user.user_id))

    assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED
    assert "is not registered in a domain" in str(exc.value)
