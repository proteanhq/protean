from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.utils import Processing
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

handled: list[str] = []


class Register(BaseCommand):
    user_id = Identifier()
    email = String()


class Registered(BaseEvent):
    user_id = Identifier()
    email = String()


class User(BaseAggregate):
    user_id = Identifier(identifier=True)
    email = String()

    @classmethod
    def register(cls, command: Register) -> "User":
        user = cls(user_id=command.user_id, email=command.email)
        user.raise_(Registered(user_id=command.user_id, email=command.email))
        return user

    @apply
    def registered(self, _: Registered) -> None:
        pass


class UserCommandHandler(BaseCommandHandler):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        current_domain.repository_for(User).add(User.register(command))


class UserEventHandler(BaseEventHandler):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        handled.append(event.user_id)


def _register(test_domain, mode: str) -> None:
    test_domain.config["event_processing"] = mode
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(Registered, part_of=User)
    test_domain.register(UserCommandHandler, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.init(traverse=False)


def _process_one(test_domain) -> str:
    identifier = str(uuid4())
    test_domain.process(Register(user_id=identifier, email="john@example.com"))
    return identifier


@pytest.fixture(autouse=True)
def _reset():
    handled.clear()
    yield
    handled.clear()


@pytest.mark.eventstore
def test_sync_mode_dispatches_handler_inline_on_commit(test_domain):
    _register(test_domain, Processing.SYNC.value)

    identifier = _process_one(test_domain)

    assert handled == [identifier]


@pytest.mark.eventstore
def test_async_mode_defers_event_to_store_without_inline_dispatch(test_domain):
    _register(test_domain, Processing.ASYNC.value)

    identifier = _process_one(test_domain)

    # In async mode the engine's subscription runs the handlers later, so an
    # inline dispatch here would run each handler twice.
    assert handled == []

    # A mutant that drops the store append would lose the event. `handled` stays
    # empty either way, so the test reads the event back from the store.
    registered = [
        message
        for message in test_domain.event_store.read("$all")
        if message.metadata.headers.type == Registered.__type__
    ]
    assert len(registered) == 1
    assert registered[0].data["user_id"] == identifier
