import pytest

from protean import Aggregate, Command, CommandHandler
from protean.server import Engine
from protean.utils.mixins import handle


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    user_id: str | None = None
    email: str | None = None


class Activate(Command, part_of=User):
    user_id: str | None = None


def dummy(*args):
    pass


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register) -> None:
        dummy(self, command)

    @handle(Activate)
    def activate(self, command: Activate) -> None:
        dummy(self, command)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Activate)
    test_domain.register(UserCommandHandler)
    test_domain.init(traverse=False)


@pytest.fixture
def engine(test_domain):
    return Engine(test_domain, test_mode=True)


def test_command_handler_subscriptions(engine):
    """CommandDispatcher groups handlers by stream into a single subscription."""
    assert len(engine._subscriptions) == 1

    subscription_key = "commands:test::user:command"
    assert subscription_key in engine._subscriptions
    assert (
        engine._subscriptions[subscription_key].stream_category == "test::user:command"
    )
