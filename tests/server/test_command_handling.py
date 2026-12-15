from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils import Processing
from protean.utils.eventing import Message
from protean.utils.mixins import handle

counter = 0


class User(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(Command, part_of=User):
    user_id: Identifier()
    email: String()


class Activate(Command, part_of=User):
    user_id: Identifier()


def dummy(*args):
    global counter
    counter += 1


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register) -> None:
        dummy(command)

    @handle(Activate)
    def activate(self, command: Activate) -> None:
        dummy(command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Activate)
    test_domain.register(UserCommandHandler)
    test_domain.init(traverse=False)


@pytest.fixture(autouse=True)
def reset_counter():
    global counter
    counter = 0

    yield


@pytest.mark.asyncio
async def test_handler_invocation(test_domain):
    identifier = str(uuid4())
    command = Register(
        user_id=identifier,
        email="john.doe@example.com",
    )
    enriched_command = test_domain._enrich_command(command, True)
    message = Message.from_domain_object(enriched_command)

    engine = Engine(domain=test_domain, test_mode=True)
    await engine.handle_message(UserCommandHandler, message)

    assert counter == 1


def test_synchronous_command_is_not_handled_asynchronously(test_domain):
    test_domain.config["command_processing"] = Processing.SYNC.value

    identifier = str(uuid4())
    command = Register(
        user_id=identifier,
        email="john.doe@example.com",
    )
    test_domain.process(command)

    messages = test_domain.event_store.read("test::user:command")
    assert len(messages) == 1

    engine = Engine(domain=test_domain, test_mode=True)
    engine.run()

    assert counter == 1
