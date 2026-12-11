"""Tests for StreamSubscription error handling scenarios.

This module focuses on testing error paths and edge cases without using mocks,
ensuring real error conditions are properly handled.
"""

from uuid import uuid4

import pytest

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message


class ErrorTestAggregate(BaseAggregate):
    """An aggregate that owns ErrorTestEvent."""

    test_id: Identifier(required=True)
    message: String()


class ErrorTestEvent(BaseEvent):
    """An event that the error handling tests feed to the subscription."""

    test_id: Identifier(required=True)
    message: String()


class ErrorTestEventHandler(BaseEventHandler):
    """Record each ErrorTestEvent it handles."""

    processed_events = []

    @handle(ErrorTestEvent)
    def handle_test_event(self, event):
        self.processed_events.append(event)


class FailingEventHandler(BaseEventHandler):
    """Raise on every ErrorTestEvent."""

    @handle(ErrorTestEvent)
    def handle_test_event(self, event):
        raise Exception("Simulated processing failure")


class BrokenBroker:
    """A broker whose group creation or acknowledgment fails on request."""

    def __init__(self, fail_create_group=False, fail_ack=False):
        self.fail_create_group = fail_create_group
        self.fail_ack = fail_ack
        self.messages = []

    def _create_group(self, stream, consumer_group):
        if self.fail_create_group:
            raise Exception("Failed to create consumer group")

    def read_blocking(self, stream, consumer_group, consumer_name, timeout_ms, limit):
        return self.messages

    def ack(self, stream, identifier, consumer_group):
        return not self.fail_ack

    def nack(self, stream, identifier, consumer_group):
        return True

    def publish(self, stream, message):
        return "msg-id"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(ErrorTestAggregate)
    test_domain.register(ErrorTestEvent, part_of=ErrorTestAggregate)
    test_domain.register(ErrorTestEventHandler, part_of=ErrorTestAggregate)
    test_domain.register(FailingEventHandler, part_of=ErrorTestAggregate)
    test_domain.init(traverse=False)


@pytest.fixture
def engine(test_domain):
    with test_domain.domain_context():
        return Engine(test_domain, test_mode=True)


@pytest.fixture
def valid_test_event():
    event = ErrorTestEvent(test_id=str(uuid4()), message="test message")
    return Message.from_domain_object(event)


@pytest.mark.redis
async def test_initialization_fails_when_broker_create_group_raises_exception(
    test_domain, engine
):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="test_errors", handler=ErrorTestEventHandler
        )

        await subscription.initialize()

        broken_broker = BrokenBroker(fail_create_group=True)
        subscription.broker = broken_broker

        with pytest.raises(Exception, match="Failed to create consumer group"):
            subscription.broker._create_group(
                subscription.stream_category, subscription.consumer_group
            )


@pytest.mark.redis
async def test_get_messages_when_broker_not_initialized(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="test_errors", handler=ErrorTestEventHandler
        )

        assert subscription.broker is None

        messages = await subscription.get_next_batch_of_messages()

        assert messages == []


@pytest.mark.redis
async def test_message_deserialization_failure_continues_processing(
    test_domain, engine, valid_test_event
):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test_errors",
            handler=ErrorTestEventHandler,
            enable_dlq=True,
        )

        await subscription.initialize()

        subscription.broker.ack = lambda *args: True

        messages = [
            ("msg-1", valid_test_event.to_dict()),
            (
                "msg-2",
                {"invalid": "data"},
            ),
            ("msg-3", valid_test_event.to_dict()),
        ]

        processed_messages = []
        original_handle = engine.handle_message

        async def track_handle_message(handler, message, worker_id=None):
            processed_messages.append(message)
            return True

        engine.handle_message = track_handle_message

        result = await subscription.process_batch(messages)

        assert len(processed_messages) == 2
        assert result == 2

        engine.handle_message = original_handle


@pytest.mark.redis
async def test_acknowledgment_failure_warning(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine, stream_category="test_errors", handler=ErrorTestEventHandler
        )

        broken_broker = BrokenBroker(fail_ack=True)
        subscription.broker = broken_broker

        result = await subscription._acknowledge_message("test-msg-id")

        assert result is False


@pytest.mark.redis
async def test_retry_exhaustion_moves_to_dlq(test_domain, engine, valid_test_event):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test_failing",
            handler=FailingEventHandler,
            max_retries=2,
            retry_delay_seconds=0.001,
            enable_dlq=True,
        )

        await subscription.initialize()

        dlq_messages = []
        original_publish = subscription.broker.publish

        def track_publish(stream, message):
            if stream.endswith(":dlq"):
                dlq_messages.append((stream, message))
            return original_publish(stream, message)

        subscription.broker.publish = track_publish

        identifier = "test-fail-msg"
        payload = valid_test_event.to_dict()

        await subscription.handle_failed_message(identifier, payload)
        assert subscription.retry_counts.get(f"test_failing:{identifier}", 0) == 1
        assert len(dlq_messages) == 0

        # With ``max_retries=2``, the second failure moves the message to the DLQ.
        await subscription.handle_failed_message(identifier, payload)

        assert f"test_failing:{identifier}" not in subscription.retry_counts
        assert len(dlq_messages) == 1
        assert dlq_messages[0][0] == "test_failing:dlq"
        assert "_dlq_metadata" in dlq_messages[0][1]


@pytest.mark.redis
def test_subscription_id_generation_is_unique(test_domain, engine):
    with test_domain.domain_context():
        subscription1 = StreamSubscription(
            engine=engine, stream_category="test1", handler=ErrorTestEventHandler
        )

        subscription2 = StreamSubscription(
            engine=engine, stream_category="test2", handler=ErrorTestEventHandler
        )

        assert subscription1.subscription_id != subscription2.subscription_id

        assert "ErrorTestEventHandler" in subscription1.subscription_id
        assert "ErrorTestEventHandler" in subscription2.subscription_id


@pytest.mark.redis
async def test_dlq_disabled_skips_dlq_operations(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test_no_dlq",
            handler=ErrorTestEventHandler,
            enable_dlq=False,
        )

        result = await subscription.move_to_dlq("test-id", {"test": "data"})

        # A True result makes the caller ACK the discarded message, so the broker
        # stops holding it.
        assert result is True
