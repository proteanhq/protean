from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.fields import auto
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

counter = 0


def count_up():
    global counter
    counter += 1


class Register(Command, part_of="User"):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Registered(Event, part_of="User"):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None
    address: str | None = None

    is_registered: bool | None = None

    @classmethod
    def register(cls, command: Register) -> "User":
        user = cls(
            user_id=command.user_id,
            email=command.email,
            name=command.name,
            password_hash=command.password_hash,
        )
        user.raise_(
            Registered(
                user_id=command.user_id,
                email=command.email,
                name=command.name,
                password_hash=command.password_hash,
            )
        )

        return user

    @apply
    def registered(self, event: Registered) -> None:
        self.user_id = event.user_id
        self.is_registered = True


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        user = User.register(command)
        current_domain.repository_for(User).add(user)


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def registered(self, _: Registered) -> None:
        count_up()


class UserMetrics(EventHandler, part_of=User):
    @handle(Registered)
    def count_registrations(self, _: EventHandler) -> None:
        count_up()


@pytest.mark.eventstore
def test_inline_event_processing_in_sync_mode(test_domain):
    global counter
    counter = 0

    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(UserCommandHandler)
    test_domain.register(UserEventHandler)
    test_domain.register(UserMetrics)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        Register(
            user_id=identifier,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )

    assert counter == 2
