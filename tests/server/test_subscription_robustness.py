import logging
from uuid import uuid4

import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription.broker_subscription import BrokerSubscription
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.utils.eventing import Message, Metadata
from protean.utils.mixins import handle

logger = logging.getLogger(__name__)

event_handler_counter = 0
error_handler_counter = 0
broker_counter = 0


# @apply resolves the event type hints, so the events come first.
class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()
    password_hash: String()


class SyncRegistered(BaseEvent):
    """A registration that the tests send with the synchronous flag."""

    id: Identifier()
    email: String()
    name: String()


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
    def on_sync_registered(self, event: SyncRegistered) -> None:
        self.email = event.email
        self.name = event.name

    @apply
    def on_email_sent(self, event: EmailSent) -> None:
        pass

    def register(self, event_cls=None):
        if event_cls == SyncRegistered:
            self.raise_(SyncRegistered(id=self.id, email=self.email, name=self.name))
        elif event_cls == EmailSent:
            self.raise_(EmailSent(id=self.id, email=self.email))
        else:
            self.raise_(
                Registered(
                    id=self.id,
                    email=self.email,
                    name=self.name,
                    password_hash=self.password_hash,
                )
            )


class CountingEventHandler(BaseEventHandler):
    """Counts each event it handles."""

    @handle(Registered)
    def handle_registered(self, event):
        global event_handler_counter
        event_handler_counter += 1

    @handle(EmailSent)
    def handle_email_sent(self, event):
        global event_handler_counter
        event_handler_counter += 1


class FailingEventHandler(BaseEventHandler):
    """Raises on Registered and handles EmailSent."""

    @handle(Registered)
    def handle_registered(self, event):
        global event_handler_counter
        event_handler_counter += 1
        raise Exception("Intentional exception for testing")

    @handle(EmailSent)
    def handle_email_sent(self, event):
        global event_handler_counter
        event_handler_counter += 1

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class UnhandledExceptionEventHandler(BaseEventHandler):
    """Raises on Registered.

    Its error handler does nothing, so ``handle_message`` still reports the
    failure.
    """

    @handle(Registered)
    def handle_registered(self, event):
        global event_handler_counter
        event_handler_counter += 1
        raise RuntimeError("Unhandled exception in event handler")

    @classmethod
    def handle_error(cls, exc, message):
        pass


class CountingSubscriber(BaseSubscriber):
    """Counts each message it receives."""

    def __call__(self, data: dict):
        global broker_counter
        broker_counter += 1


class FailingSubscriber(BaseSubscriber):
    """Raises on every message."""

    def __call__(self, data: dict):
        global broker_counter
        broker_counter += 1
        raise Exception("Intentional exception for testing")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


@pytest.fixture(autouse=True)
def reset_counters():
    global event_handler_counter, error_handler_counter, broker_counter
    event_handler_counter = 0
    error_handler_counter = 0
    broker_counter = 0


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(SyncRegistered, part_of=User)
    test_domain.register(EmailSent, part_of=User)

    test_domain.register(CountingEventHandler, part_of=User)
    test_domain.register(FailingEventHandler, part_of=User)
    test_domain.register(UnhandledExceptionEventHandler, part_of=User)

    test_domain.register(CountingSubscriber, stream="success_stream")
    test_domain.register(FailingSubscriber, stream="failure_stream")

    test_domain.init(traverse=False)


def create_event_message(event_cls, user_id, asynchronous=True, **kwargs):
    from protean.utils.eventing import EventStoreMeta

    user = User(id=user_id, **kwargs)
    user.register(event_cls if event_cls in [SyncRegistered, EmailSent] else None)

    event = user._events[-1]
    message = Message.from_domain_object(event)

    # EventStoreMeta gives the subscription a position to track.
    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(position=1, global_position=1)

    metadata_dict["domain"]["asynchronous"] = asynchronous

    message.metadata = Metadata(**metadata_dict)

    return message


@pytest.mark.asyncio
async def test_subscription_process_batch_with_asynchronous_flag(test_domain, caplog):
    engine = Engine(domain=test_domain, test_mode=False)

    subscription = EventStoreSubscription(
        engine,
        "test",
        CountingEventHandler,
        messages_per_tick=10,
        position_update_interval=1,
    )

    messages = []

    # The subscription skips a synchronous message.
    user_id = str(uuid4())
    sync_message = create_event_message(
        SyncRegistered,
        user_id,
        asynchronous=False,
        email="sync@example.com",
        name="Sync User",
    )
    messages.append(sync_message)

    async_message = create_event_message(
        Registered,
        user_id,
        asynchronous=True,
        email="async@example.com",
        name="Async User",
        password_hash="hash",
    )
    messages.append(async_message)

    with caplog.at_level(logging.DEBUG):
        result = await subscription.process_batch(messages)

        assert event_handler_counter == 1
        assert result == 1

        assert (
            f"[CountingEventHandler] Received {async_message.metadata.headers.type}"
            in caplog.text
        )

        position_messages = test_domain.event_store.read(
            "position-tests.server.test_subscription_robustness.CountingEventHandler-test"
        )
        assert len(position_messages) > 0


@pytest.mark.asyncio
async def test_subscription_process_batch_exception_handling(test_domain, caplog):
    engine = Engine(domain=test_domain, test_mode=False)

    subscription = EventStoreSubscription(
        engine,
        "test",
        UnhandledExceptionEventHandler,
        messages_per_tick=10,
        position_update_interval=1,
    )

    user_id = str(uuid4())
    failing_message = create_event_message(
        Registered,
        user_id,
        email="test@example.com",
        name="Test User",
        password_hash="hash",
    )

    global event_handler_counter
    event_handler_counter = 0

    with caplog.at_level(logging.ERROR):
        result = await subscription.process_batch([failing_message])

        assert event_handler_counter == 1
        assert result == 0

        assert "engine.message_failed" in caplog.text
        assert "Unhandled exception in event handler" in caplog.text

        # The subscription writes the position even though the handler failed.
        position_messages = test_domain.event_store.read(
            "position-tests.server.test_subscription_robustness.UnhandledExceptionEventHandler-test"
        )
        assert len(position_messages) > 0


@pytest.mark.asyncio
async def test_broker_subscription_process_batch_exception_handling(
    test_domain, caplog
):
    engine = Engine(domain=test_domain, test_mode=False)

    broker = test_domain.brokers["default"]

    subscription = BrokerSubscription(
        engine,
        broker,
        "failure_stream",
        FailingSubscriber,
        messages_per_tick=10,
        # Retry at once: this test is about error handling, not the delay.
        retry_delay_seconds=0,
    )

    messages = [
        (str(uuid4()), {"message": "Test message 1"}),
        (str(uuid4()), {"message": "Test message 2"}),
    ]

    with caplog.at_level(logging.ERROR):
        result = await subscription.process_batch(messages)

        assert result == 0

        assert error_handler_counter >= 2

        assert "broker.message_failed" in caplog.text
        assert "Intentional exception for testing" in caplog.text


@pytest.mark.asyncio
async def test_subscription_with_mixed_success_and_failure(test_domain, caplog):
    global event_handler_counter, error_handler_counter
    event_handler_counter = 0
    error_handler_counter = 0

    engine = Engine(domain=test_domain, test_mode=False)

    subscription = EventStoreSubscription(
        engine,
        "test",
        FailingEventHandler,
        messages_per_tick=10,
        position_update_interval=1,
    )

    messages = []
    user_id = str(uuid4())

    failing_message = create_event_message(
        Registered,
        user_id,
        email="fail@example.com",
        name="Failing User",
        password_hash="hash",
    )
    messages.append(failing_message)

    succeeding_message = create_event_message(
        EmailSent, user_id, email="success@example.com"
    )
    messages.append(succeeding_message)

    with caplog.at_level(logging.ERROR):
        result = await subscription.process_batch(messages)

        assert result == 1

        assert "engine.message_failed" in caplog.text
        assert "Intentional exception for testing" in caplog.text

        assert event_handler_counter >= 1
        assert error_handler_counter >= 1

        position_messages = test_domain.event_store.read(
            "position-tests.server.test_subscription_robustness.FailingEventHandler-test"
        )
        assert len(position_messages) == 2
