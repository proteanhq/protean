from uuid import uuid4

import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils import Processing
from protean.utils.eventing import Message
from protean.utils.mixins import handle

handler_counter = 0
error_handler_counter = 0
error_in_error_handler_counter = 0
broker_handler_counter = 0
broker_error_handler_counter = 0


@pytest.fixture(autouse=True)
def reset_counters():
    global handler_counter, error_handler_counter, error_in_error_handler_counter
    global broker_handler_counter, broker_error_handler_counter

    handler_counter = 0
    error_handler_counter = 0
    error_in_error_handler_counter = 0
    broker_handler_counter = 0
    broker_error_handler_counter = 0


class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()
    password_hash: String()


class Register(BaseCommand):
    email: String()
    name: String()
    password_hash: String()


class RegisterWithError(BaseCommand):
    email: String()
    name: String()
    password_hash: String()


class RegisterWithErrorInErrorHandler(BaseCommand):
    email: String()
    name: String()
    password_hash: String()


class User(BaseAggregate):
    email: String()
    name: String()
    password_hash: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash


class NormalEventHandler(BaseEventHandler):
    """Succeeds on every event."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1


class ErrorEventHandler(BaseEventHandler):
    """Raises on every event and counts its error hook calls."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class ErrorInErrorHandlerEventHandler(BaseEventHandler):
    """Raises on every event and in its error hook."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_in_error_handler_counter
        error_in_error_handler_counter += 1
        raise Exception("Error in error handler")


class NormalCommandHandler(BaseCommandHandler):
    """Succeeds on every command."""

    @handle(Register)
    def handle_register(self, command):
        global handler_counter
        handler_counter += 1


class ErrorCommandHandler(BaseCommandHandler):
    """Raises on every command and counts its error hook calls."""

    @handle(RegisterWithError)
    def handle_register(self, command):
        global handler_counter
        handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class ErrorInErrorHandlerCommandHandler(BaseCommandHandler):
    """Raises on every command and in its error hook."""

    @handle(RegisterWithErrorInErrorHandler)
    def handle_register(self, command):
        global handler_counter
        handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_in_error_handler_counter
        error_in_error_handler_counter += 1
        raise Exception("Error in error handler")


class NormalSubscriber(BaseSubscriber):
    """Succeeds on every message."""

    def __call__(self, data):
        global broker_handler_counter
        broker_handler_counter += 1


class ErrorSubscriber(BaseSubscriber):
    """Raises on every message and counts its error hook calls."""

    def __call__(self, data):
        global broker_handler_counter
        broker_handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global broker_error_handler_counter
        broker_error_handler_counter += 1


class ErrorInErrorHandlerSubscriber(BaseSubscriber):
    """Raises on every message and in its error hook."""

    def __call__(self, data):
        global broker_handler_counter
        broker_handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global broker_error_handler_counter
        broker_error_handler_counter += 1
        raise Exception("Error in error handler")


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value
    test_domain.config["command_processing"] = Processing.ASYNC.value

    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(Register, part_of=User)
    test_domain.register(RegisterWithError, part_of=User)
    test_domain.register(RegisterWithErrorInErrorHandler, part_of=User)

    test_domain.register(NormalEventHandler, part_of=User)
    test_domain.register(ErrorEventHandler, part_of=User)
    test_domain.register(ErrorInErrorHandlerEventHandler, part_of=User)
    test_domain.register(NormalCommandHandler, part_of=User)
    test_domain.register(ErrorCommandHandler, part_of=User)
    test_domain.register(ErrorInErrorHandlerCommandHandler, part_of=User)

    test_domain.register(NormalSubscriber, stream="normal_stream")
    test_domain.register(ErrorSubscriber, stream="error_stream")
    test_domain.register(
        ErrorInErrorHandlerSubscriber, stream="error_in_error_handler_stream"
    )

    test_domain.init(traverse=False)


@pytest.mark.asyncio
async def test_event_handler_error_handling(test_domain, caplog):
    user_id = str(uuid4())
    user = User(
        id=user_id, email="john.doe@example.com", name="John Doe", password_hash="hash"
    )
    user.raise_(
        Registered(
            id=user_id,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )
    message = Message.from_domain_object(user._events[-1])

    engine = Engine(domain=test_domain, test_mode=True)

    await engine.handle_message(NormalEventHandler, message)
    assert handler_counter == 1
    assert error_handler_counter == 0

    await engine.handle_message(ErrorEventHandler, message)
    assert handler_counter == 2
    assert error_handler_counter == 1

    await engine.handle_message(ErrorInErrorHandlerEventHandler, message)
    assert handler_counter == 3
    assert error_in_error_handler_counter == 1

    assert not engine.shutting_down

    error_logs = [record for record in caplog.records if record.levelname == "ERROR"]
    # Each failing case logs at least one error.
    assert len(error_logs) >= 3

    assert any("engine.error_handler_failed" in record.message for record in error_logs)
    assert "engine.message_failed" in caplog.text
    assert "Intentional exception for testing" in caplog.text
    assert "Error in error handler" in caplog.text


@pytest.mark.asyncio
async def test_command_handler_error_handling(test_domain, caplog):
    # Each handler class handles its own command type, so each gets its own message.
    def message_for(cmd):
        return Message.from_domain_object(
            test_domain._enrich_command(cmd, asynchronous=True)
        )

    normal_message = message_for(
        Register(email="john.doe@example.com", name="John Doe", password_hash="hash")
    )
    error_message = message_for(
        RegisterWithError(
            email="john.doe@example.com", name="John Doe", password_hash="hash"
        )
    )
    error_in_error_message = message_for(
        RegisterWithErrorInErrorHandler(
            email="john.doe@example.com", name="John Doe", password_hash="hash"
        )
    )

    engine = Engine(domain=test_domain, test_mode=True)

    await engine.handle_message(NormalCommandHandler, normal_message)
    assert handler_counter == 1
    assert error_handler_counter == 0

    await engine.handle_message(ErrorCommandHandler, error_message)
    assert handler_counter == 2
    assert error_handler_counter == 1

    await engine.handle_message(
        ErrorInErrorHandlerCommandHandler, error_in_error_message
    )
    assert handler_counter == 3
    assert error_in_error_handler_counter == 1

    assert not engine.shutting_down

    error_logs = [record for record in caplog.records if record.levelname == "ERROR"]
    # Each failing case logs at least one error.
    assert len(error_logs) >= 3

    assert any("engine.error_handler_failed" in record.message for record in error_logs)


@pytest.mark.asyncio
async def test_subscriber_error_handling(test_domain, caplog):
    test_message = {"data": "test_data"}

    engine = Engine(domain=test_domain, test_mode=True)

    await engine.handle_broker_message(NormalSubscriber, test_message)
    assert broker_handler_counter == 1
    assert broker_error_handler_counter == 0

    await engine.handle_broker_message(ErrorSubscriber, test_message)
    assert broker_handler_counter == 2
    assert broker_error_handler_counter == 1

    await engine.handle_broker_message(ErrorInErrorHandlerSubscriber, test_message)
    assert broker_handler_counter == 3
    assert broker_error_handler_counter == 2

    assert not engine.shutting_down

    error_logs = [record for record in caplog.records if record.levelname == "ERROR"]
    # Each failing case logs at least one error.
    assert len(error_logs) >= 3

    assert any("broker.error_handler_failed" in record.message for record in error_logs)
    assert "broker.message_failed" in caplog.text
    assert "Intentional exception for testing" in caplog.text
    assert "Error in error handler" in caplog.text
