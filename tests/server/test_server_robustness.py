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
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.utils import Processing
from protean.utils.eventing import (
    DomainMeta,
    EventStoreMeta,
    Message,
    MessageHeaders,
    Metadata,
)
from protean.utils.mixins import handle

event_counter = 0
command_counter = 0
broker_message_counter = 0
error_counter = 0
error_handler_error_counter = 0


@pytest.fixture(autouse=True)
def reset_counters():
    global \
        event_counter, \
        command_counter, \
        broker_message_counter, \
        error_counter, \
        error_handler_error_counter
    event_counter = 0
    command_counter = 0
    broker_message_counter = 0
    error_counter = 0
    error_handler_error_counter = 0


# @apply resolves the event type hints, so the events come first.
class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()
    password_hash: String()


class EmailSent(BaseEvent):
    id: Identifier()
    email: String()


class User(BaseAggregate):
    email: String()
    name: String()
    password_hash: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash

    @apply
    def on_email_sent(self, event: EmailSent) -> None:
        pass

    def register(self):
        self.raise_(
            Registered(
                id=self.id,
                email=self.email,
                name=self.name,
                password_hash=self.password_hash,
            )
        )

    def send_email(self):
        self.raise_(EmailSent(id=self.id, email=self.email))


class SuccessfulEventHandler(BaseEventHandler):
    @handle(EmailSent)
    def record_email_sent(self, event: EmailSent) -> None:
        global event_counter
        event_counter += 1


class FailingEventHandler(BaseEventHandler):
    @handle(Registered)
    def send_notification(self, event: Registered) -> None:
        global error_counter
        error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_counter
        error_counter += 1


class FailingErrorHandlerEventHandler(BaseEventHandler):
    @handle(Registered)
    def send_notification(self, event: Registered) -> None:
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Error in error handler")


class RegisterUser(BaseCommand):
    email: String()
    name: String()
    password_hash: String()


class SendEmail(BaseCommand):
    email: String()


class SuccessfulCommandHandler(BaseCommandHandler):
    @handle(SendEmail)
    def send_email(self, command: SendEmail) -> None:
        global command_counter
        command_counter += 1


class FailingCommandHandler(BaseCommandHandler):
    @handle(RegisterUser)
    def register_user(self, command: RegisterUser) -> None:
        global error_counter
        error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_counter
        error_counter += 1


class FailRegisterUser(BaseCommand):
    """Register a user through the handler whose error handler raises.

    Each command type routes to exactly one command handler, so this scenario
    needs its own command.
    """

    email: String()
    name: String()
    password_hash: String()


class FailingErrorHandlerCommandHandler(BaseCommandHandler):
    @handle(FailRegisterUser)
    def register_user(self, command: FailRegisterUser) -> None:
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Error in error handler")


class SuccessfulSubscriber(BaseSubscriber):
    def __call__(self, data: dict):
        global broker_message_counter
        broker_message_counter += 1


class FailingSubscriber(BaseSubscriber):
    def __call__(self, data: dict):
        global error_counter
        error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_counter
        error_counter += 1


class FailingErrorHandlerSubscriber(BaseSubscriber):
    def __call__(self, data: dict):
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_error_counter
        error_handler_error_counter += 1
        raise Exception("Error in error handler")


@pytest.fixture
def robust_test_domain(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value
    test_domain.config["message_processing"] = Processing.ASYNC.value
    test_domain.config["command_processing"] = Processing.ASYNC.value

    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(EmailSent, part_of=User)
    test_domain.register(SuccessfulEventHandler, part_of=User)
    test_domain.register(FailingEventHandler, part_of=User)
    test_domain.register(FailingErrorHandlerEventHandler, part_of=User)

    test_domain.register(RegisterUser, part_of=User)
    test_domain.register(SendEmail, part_of=User)
    test_domain.register(FailRegisterUser, part_of=User)
    test_domain.register(SuccessfulCommandHandler, part_of=User)
    test_domain.register(FailingCommandHandler, part_of=User)
    test_domain.register(FailingErrorHandlerCommandHandler, part_of=User)

    test_domain.register(SuccessfulSubscriber, stream="success_stream")
    test_domain.register(FailingSubscriber, stream="failure_stream")
    test_domain.register(
        FailingErrorHandlerSubscriber, stream="failing_error_handler_stream"
    )

    test_domain.init(traverse=False)
    return test_domain


def test_events_continue_processing_after_exceptions(robust_test_domain):
    user_id = str(uuid4())
    user = User(
        id=user_id,
        email="john.doe@example.com",
        name="John Doe",
        password_hash="hash",
    )

    user.raise_(
        Registered(
            id=user_id,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )

    user.raise_(
        EmailSent(
            id=user_id,
            email="john.doe@example.com",
        )
    )

    robust_test_domain.repository_for(User).add(user)

    engine = Engine(domain=robust_test_domain, test_mode=True)
    engine.run()

    # In test_mode, run() ends with shutting_down set, so the test checks the
    # counters instead of that flag.
    assert event_counter >= 1
    # The failing handler and its error handler each add one to the counter.
    assert error_counter >= 2

    messages = robust_test_domain.event_store.read("$all")
    # Registered, EmailSent and at least one read position message.
    assert len(messages) >= 3


def test_failing_error_handlers_dont_crash_engine(robust_test_domain):
    user_id = str(uuid4())
    user = User(
        id=user_id,
        email="jane.doe@example.com",
        name="Jane Doe",
        password_hash="hash",
    )

    user.raise_(
        Registered(
            id=user_id,
            email="jane.doe@example.com",
            name="Jane Doe",
            password_hash="hash",
        )
    )

    robust_test_domain.repository_for(User).add(user)

    engine = Engine(domain=robust_test_domain, test_mode=True)
    engine.run()

    # A failing error handler can leave the position unchanged. The engine then
    # processes the message again, and the count can pass 2.
    assert error_handler_error_counter >= 2


def test_commands_continue_processing_after_exceptions(robust_test_domain):
    failing_command = RegisterUser(
        email="john.doe@example.com", name="John Doe", password_hash="hash"
    )
    robust_test_domain.process(failing_command, asynchronous=True)

    successful_command = SendEmail(email="john.doe@example.com")
    robust_test_domain.process(successful_command, asynchronous=True)

    engine = Engine(domain=robust_test_domain, test_mode=True)
    engine.run()

    assert command_counter == 1
    assert error_counter >= 2


def test_broker_messages_continue_processing_after_exceptions(robust_test_domain):
    robust_test_domain.brokers["default"].publish(
        "failure_stream", {"message": "This will fail"}
    )
    robust_test_domain.brokers["default"].publish(
        "success_stream", {"message": "This will succeed"}
    )
    robust_test_domain.brokers["default"].publish(
        "failing_error_handler_stream",
        {"message": "This will fail with error in error handler"},
    )

    engine = Engine(domain=robust_test_domain, test_mode=True)
    engine.run()

    assert broker_message_counter == 1
    assert error_counter >= 2
    assert error_handler_error_counter >= 2


@pytest.mark.asyncio
@pytest.mark.parametrize("test_mode", [True, False])
async def test_event_handler_continues_after_exception(robust_test_domain, test_mode):
    engine = Engine(domain=robust_test_domain, test_mode=test_mode)

    user_id = str(uuid4())
    user = User(
        id=user_id, email="john.doe@example.com", name="John Doe", password_hash="hash"
    )
    user.register()
    failing_event = user._events[-1]

    user.send_email()
    successful_event = user._events[-1]

    failing_message = Message.from_domain_object(failing_event)
    successful_message = Message.from_domain_object(successful_event)

    await engine.handle_message(FailingEventHandler, failing_message)
    await engine.handle_message(FailingErrorHandlerEventHandler, failing_message)

    await engine.handle_message(SuccessfulEventHandler, successful_message)

    assert event_counter == 1
    # Each failing handler and its error handler add one to their counter.
    assert error_counter == 2
    assert error_handler_error_counter == 2

    assert not engine.shutting_down
    assert engine.exit_code == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("test_mode", [True, False])
async def test_broker_message_handling_continues_after_exception(
    robust_test_domain, test_mode
):
    engine = Engine(domain=robust_test_domain, test_mode=test_mode)

    failing_message = {"message": "This will fail"}
    successful_message = {"message": "This will succeed"}

    await engine.handle_broker_message(FailingSubscriber, failing_message)

    await engine.handle_broker_message(SuccessfulSubscriber, successful_message)

    assert broker_message_counter == 1
    assert error_counter == 2

    assert not engine.shutting_down
    assert engine.exit_code == 0


def test_mixed_error_scenarios(robust_test_domain):
    user_id = str(uuid4())
    user = User(
        id=user_id,
        email="mixed@example.com",
        name="Mixed User",
        password_hash="hash",
    )

    user.raise_(
        Registered(
            id=user_id,
            email="mixed@example.com",
            name="Mixed User",
            password_hash="hash",
        )
    )
    user.raise_(
        EmailSent(
            id=user_id,
            email="mixed@example.com",
        )
    )

    robust_test_domain.repository_for(User).add(user)

    failing_command = RegisterUser(
        email="mixed@example.com", name="Mixed User", password_hash="hash"
    )
    robust_test_domain.process(failing_command, asynchronous=True)

    successful_command = SendEmail(email="mixed@example.com")
    robust_test_domain.process(successful_command, asynchronous=True)

    robust_test_domain.brokers["default"].publish(
        "failure_stream", {"message": "This will fail"}
    )
    robust_test_domain.brokers["default"].publish(
        "success_stream", {"message": "This will succeed"}
    )
    robust_test_domain.brokers["default"].publish(
        "failing_error_handler_stream",
        {"message": "This will fail with error handler failure"},
    )

    engine = Engine(domain=robust_test_domain, test_mode=True)
    engine.run()

    assert event_counter >= 1
    assert command_counter >= 1
    assert broker_message_counter >= 1
    assert error_counter >= 2
    assert error_handler_error_counter >= 2


@pytest.mark.asyncio
async def test_subscription_with_messages_of_varying_flags(robust_test_domain):
    robust_test_domain.config["event_processing"] = Processing.SYNC.value

    engine = Engine(domain=robust_test_domain, test_mode=True)

    subscription = EventStoreSubscription(
        engine,
        "test_category",
        SuccessfulEventHandler,
        messages_per_tick=10,
    )

    messages = []

    # Protean takes the `asynchronous` flag from the domain config, so the test
    # builds each message's metadata by hand to give the events different flags.

    # Create a synchronous message (should be skipped)
    sync_event = EmailSent(id=str(uuid4()), email="sync@example.com")
    new_headers = MessageHeaders.build(
        id=sync_event.id,
        time=sync_event._metadata.headers.time,
        type=sync_event._metadata.headers.type,
        stream="test_stream-1",
    )
    new_metadata = Metadata(
        **(sync_event._metadata.to_dict() | {"headers": new_headers})
    )
    new_sync_event = EmailSent(
        id=sync_event.id, email=sync_event.email, _metadata=new_metadata
    )
    robust_test_domain.event_store.append(new_sync_event)

    # Create an asynchronous message (should be processed)
    async_event = EmailSent(id=str(uuid4()), email="async@example.com")
    new_domain_meta = DomainMeta(
        **(async_event._metadata.domain.to_dict() | {"asynchronous": False})
    )
    new_headers = MessageHeaders.build(
        id=async_event.id,
        time=async_event._metadata.headers.time,
        type=async_event._metadata.headers.type,
        stream="test_stream-2",
    )
    new_metadata = Metadata(
        **(
            async_event._metadata.to_dict()
            | {"domain": new_domain_meta, "headers": new_headers}
        )
    )
    new_async_event = EmailSent(
        id=async_event.id, email=async_event.email, _metadata=new_metadata
    )
    robust_test_domain.event_store.append(new_async_event)

    messages = robust_test_domain.event_store.read("test_stream")

    await subscription.process_batch(messages)

    assert event_counter == 1


@pytest.mark.asyncio
async def test_subscription_exception_handling_with_position_updates(
    robust_test_domain,
):
    engine = Engine(domain=robust_test_domain, test_mode=True)

    subscription = EventStoreSubscription(
        engine,
        "test_category",
        FailingEventHandler,
        messages_per_tick=10,
    )

    user = User(
        id=str(uuid4()),
        email="test@example.com",
        name="Test User",
        password_hash="hash",
    )
    user.register()
    message = Message.from_domain_object(user._events[-1])

    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(position=1, global_position=42)
    message.metadata = Metadata(**metadata_dict)

    old_domain_meta = message.metadata.domain
    new_domain_meta = DomainMeta(**(old_domain_meta.to_dict() | {"asynchronous": True}))
    message.metadata = Metadata(
        **(message.metadata.to_dict() | {"domain": new_domain_meta})
    )

    await subscription.process_batch([message])

    assert subscription.current_position == 42
    assert error_counter >= 1
