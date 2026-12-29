from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    Subscriber,
    apply,
)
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


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash


class Register(Command, part_of=User):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class RegisterWithError(Command, part_of=User):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class RegisterWithErrorInErrorHandler(Command, part_of=User):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class NormalEventHandler(EventHandler, part_of=User):
    """Succeeds on every event."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1


class ErrorEventHandler(EventHandler, part_of=User):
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


class ErrorInErrorHandlerEventHandler(EventHandler, part_of=User):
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


class NormalCommandHandler(CommandHandler, part_of=User):
    """Succeeds on every command."""

    @handle(Register)
    def handle_register(self, command):
        global handler_counter
        handler_counter += 1


class ErrorCommandHandler(CommandHandler, part_of=User):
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


class ErrorInErrorHandlerCommandHandler(CommandHandler, part_of=User):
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


class NormalSubscriber(Subscriber, stream="normal_stream"):
    """Succeeds on every message."""

    def __call__(self, data):
        global broker_handler_counter
        broker_handler_counter += 1


class ErrorSubscriber(Subscriber, stream="error_stream"):
    """Raises on every message and counts its error hook calls."""

    def __call__(self, data):
        global broker_handler_counter
        broker_handler_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global broker_error_handler_counter
        broker_error_handler_counter += 1


class ErrorInErrorHandlerSubscriber(Subscriber, stream="error_in_error_handler_stream"):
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

    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Register)
    test_domain.register(RegisterWithError)
    test_domain.register(RegisterWithErrorInErrorHandler)

    test_domain.register(NormalEventHandler)
    test_domain.register(ErrorEventHandler)
    test_domain.register(ErrorInErrorHandlerEventHandler)
    test_domain.register(NormalCommandHandler)
    test_domain.register(ErrorCommandHandler)
    test_domain.register(ErrorInErrorHandlerCommandHandler)

    test_domain.register(NormalSubscriber)
    test_domain.register(ErrorSubscriber)
    test_domain.register(ErrorInErrorHandlerSubscriber)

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
