from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.core.aggregate import apply
from protean.fields import field
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Register(Command, part_of="User"):
    id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @classmethod
    def register(cls, command: Register) -> "User":
        user = cls(
            id=command.id,
            email=command.email,
            name=command.name,
            password_hash=command.password_hash,
        )
        user.raise_(
            Registered(
                id=command.id,
                email=command.email,
                name=command.name,
                password_hash=command.password_hash,
            )
        )

        current_domain.repository_for(User).add(user)

        return user

    @apply
    def registered(self, event: Registered) -> None:
        self.id = event.id


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        User.register(command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(UserCommandHandler)
    test_domain.init(traverse=False)


@pytest.mark.eventstore
def test_that_events_can_be_raised_from_within_aggregates(test_domain):
    identifier = str(uuid4())
    test_domain.process(
        Register(
            id=identifier,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )

    messages = test_domain.event_store._adapter.get_category_messages("test::user")

    assert len(messages) == 1
    assert messages[0]["stream_name"] == f"test::user-{identifier}"
    assert messages[0]["type"] == Registered.__type__

    messages = test_domain.event_store._adapter.get_category_messages(
        "test::user:command"
    )

    assert len(messages) == 1
    assert messages[0]["stream_name"] == f"test::user:command-{identifier}"
    assert messages[0]["type"] == Register.__type__
