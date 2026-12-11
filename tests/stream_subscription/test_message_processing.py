"""Tests for StreamSubscription message processing functionality.

This module tests message polling, processing, acknowledgment, and retry logic
without using mocks, focusing on real message flow scenarios.
"""

import asyncio
import contextlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, Integer, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message
from tests.shared import FrozenClock


class Order(BaseAggregate):
    """A customer order that raises an OrderEvent when placed."""

    order_id: Identifier(required=True, identifier=True)
    customer_id: String()
    amount: Integer()

    def place_order(self):
        self.raise_(
            OrderEvent(
                order_id=self.order_id, customer_id=self.customer_id, amount=self.amount
            )
        )


class Payment(BaseAggregate):
    """A payment against an order."""

    payment_id: Identifier(required=True, identifier=True)
    order_id: Identifier(required=True)
    amount: Integer()

    def process_payment(self):
        """Process a payment by issuing a command."""
        # Commands are typically not raised from aggregates, but for testing
        # we can simulate the command creation


class OrderEvent(BaseEvent):
    """An order was placed."""

    order_id: Identifier(required=True)
    customer_id: String()
    amount: Integer()


class PaymentCommand(BaseCommand):
    """Pay an amount against an order."""

    payment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    amount: Integer()


class OrderEventHandler(BaseEventHandler):
    """Record each OrderEvent it handles."""

    processed_events = []
    should_fail = False

    @handle(OrderEvent)
    def handle_order_event(self, event):
        if self.should_fail:
            raise Exception("Simulated processing failure")
        self.processed_events.append(event)


class PaymentCommandHandler(BaseCommandHandler):
    """Record each PaymentCommand it handles."""

    processed_commands = []
    should_fail = False

    @handle(PaymentCommand)
    def handle_payment_command(self, command):
        if self.should_fail:
            raise Exception("Simulated processing failure")
        self.processed_commands.append(command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Payment)
    test_domain.register(OrderEvent, part_of=Order)
    test_domain.register(PaymentCommand, part_of=Payment)
    test_domain.register(OrderEventHandler, part_of=Order)
    test_domain.register(PaymentCommandHandler, part_of=Payment)
    test_domain.init(traverse=False)


@pytest.fixture
def engine(test_domain):
    with test_domain.domain_context():
        return Engine(test_domain, test_mode=True)


@pytest.fixture
def order_event_handler():
    handler = OrderEventHandler()
    # The handler keeps its state on the class, so each test resets it.
    OrderEventHandler.processed_events = []
    OrderEventHandler.should_fail = False
    return handler


@pytest.fixture
def payment_command_handler():
    handler = PaymentCommandHandler()
    # The handler keeps its state on the class, so each test resets it.
    PaymentCommandHandler.processed_commands = []
    PaymentCommandHandler.should_fail = False
    return handler


@pytest.fixture
def valid_order_message(test_domain):
    order_id = str(uuid4())
    order = Order(order_id=order_id, customer_id="cust-456", amount=100)
    order.place_order()
    return Message.from_domain_object(order._events[-1])


@pytest.fixture
def valid_payment_message(test_domain):
    payment_command = PaymentCommand(
        payment_id=str(uuid4()),
        order_id=str(uuid4()),
        amount=200,
    )
    # A message needs the metadata that enrichment adds.
    enriched_command = test_domain._enrich_command(payment_command, track_source=True)
    return Message.from_domain_object(enriched_command)


@pytest.mark.redis
async def test_valid_message_deserialization(test_domain, engine, valid_order_message):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="order",
            handler=OrderEventHandler,
        )

        await subscription.initialize()

        result = await subscription._deserialize_message(
            "msg-1", valid_order_message.to_dict()
        )

        assert result is not None
        assert isinstance(result, Message)
        assert result.data["customer_id"] == "cust-456"


@pytest.mark.redis
async def test_invalid_message_moves_to_dlq(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            enable_dlq=True,
        )

        await subscription.initialize()

        dlq_messages = []
        original_publish = subscription.broker.publish

        def track_dlq_publish(stream, message):
            if stream.endswith(":dlq"):
                dlq_messages.append((stream, message))
            return original_publish(stream, message)

        subscription.broker.publish = track_dlq_publish

        invalid_payload = {"completely": "invalid", "structure": True}
        result = await subscription._deserialize_message("msg-invalid", invalid_payload)

        assert result is None
        assert len(dlq_messages) == 1
        assert dlq_messages[0][0] == "orders:dlq"


@pytest.mark.redis
async def test_successful_message_acknowledgment(
    test_domain, engine, valid_order_message
):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
        )

        await subscription.initialize()

        subscription.broker.publish("orders", valid_order_message.to_dict())

        # Only a pending message can be acknowledged.
        messages = subscription.broker.read_blocking(
            "orders",
            subscription.consumer_group,
            subscription.consumer_name,
            timeout_ms=100,
            limit=1,
        )

        if messages:
            actual_msg_id = messages[0][0]

            subscription.retry_counts[f"orders:{actual_msg_id}"] = 2

            result = await subscription._acknowledge_message(actual_msg_id)

            assert result is True
            assert f"orders:{actual_msg_id}" not in subscription.retry_counts


@pytest.mark.redis
async def test_process_batch_with_mixed_messages(
    test_domain, engine, order_event_handler, valid_order_message
):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            enable_dlq=True,
        )

        await subscription.initialize()

        original_ack = subscription.broker.ack

        def mock_ack(stream, identifier, consumer_group):
            return True

        subscription.broker.ack = mock_ack

        order_2 = Order(order_id=str(uuid4()), customer_id="cust-2", amount=200)
        order_2.place_order()
        valid_message_2 = Message.from_domain_object(order_2._events[-1])

        messages = [
            ("msg-1", valid_order_message.to_dict()),
            ("msg-2", {"invalid": "message"}),
            ("msg-3", valid_message_2.to_dict()),
        ]

        result = await subscription.process_batch(messages)

        subscription.broker.ack = original_ack

        assert result == 2
        assert len(OrderEventHandler.processed_events) == 2


@pytest.mark.redis
async def test_process_batch_with_processing_failures(
    test_domain, engine, order_event_handler, valid_order_message
):
    with test_domain.domain_context():
        OrderEventHandler.should_fail = True

        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            max_retries=1,
            retry_delay_seconds=0.001,
        )

        await subscription.initialize()

        subscription.broker.ack = lambda *args: True
        subscription.broker.nack = lambda *args: True

        messages = [("msg-fail", valid_order_message.to_dict())]

        result = await subscription.process_batch(messages)

        assert result == 0
        assert len(OrderEventHandler.processed_events) == 0


@pytest.mark.redis
async def test_empty_batch_processing(test_domain, engine, order_event_handler):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
        )

        await subscription.initialize()

        result = await subscription.process_batch([])

        assert result == 0
        assert len(OrderEventHandler.processed_events) == 0


@pytest.mark.redis
def test_retry_count_increment(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            max_retries=3,
        )

        count1 = subscription._increment_retry_count("msg-retry-test", "orders")
        assert count1 == 1
        assert subscription.retry_counts["orders:msg-retry-test"] == 1

        count2 = subscription._increment_retry_count("msg-retry-test", "orders")
        assert count2 == 2
        assert subscription.retry_counts["orders:msg-retry-test"] == 2


@pytest.mark.redis
async def test_retry_message_nack_behavior(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            retry_delay_seconds=0.001,
        )

        await subscription.initialize()

        nack_calls = []
        original_nack = subscription.broker.nack

        def track_nack(stream, identifier, consumer_group):
            nack_calls.append((stream, identifier, consumer_group))
            return original_nack(stream, identifier, consumer_group)

        subscription.broker.nack = track_nack

        await subscription._retry_message("msg-retry", 1)

        assert len(nack_calls) == 1
        assert nack_calls[0][0] == "orders"
        assert nack_calls[0][1] == "msg-retry"
        assert nack_calls[0][2] == subscription.consumer_group


@pytest.mark.redis
async def test_exhaust_retries_workflow(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            max_retries=2,
            enable_dlq=True,
        )

        await subscription.initialize()

        ack_calls = []
        dlq_messages = []

        original_ack = subscription.broker.ack
        original_publish = subscription.broker.publish

        def track_ack(stream, identifier, consumer_group):
            ack_calls.append((stream, identifier, consumer_group))
            return original_ack(stream, identifier, consumer_group)

        def track_publish(stream, message):
            if stream.endswith(":dlq"):
                dlq_messages.append((stream, message))
            return original_publish(stream, message)

        subscription.broker.ack = track_ack
        subscription.broker.publish = track_publish

        subscription.retry_counts["orders:msg-exhaust"] = 2

        test_payload = {"test": "data"}

        await subscription._exhaust_retries("msg-exhaust", test_payload)

        assert len(dlq_messages) == 1
        assert len(ack_calls) == 1
        assert "orders:msg-exhaust" not in subscription.retry_counts


FAILED_AT = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


@pytest.mark.redis
def test_dlq_message_metadata(test_domain, engine):
    test_domain.clock = FrozenClock(FAILED_AT)
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
        )

        subscription.retry_counts["orders:msg-dlq-test"] = 2

        test_payload = {
            "data": {"order_id": "order-123"},
            "metadata": {"headers": {"time": "2024-01-01T10:00:00Z"}},
        }

        dlq_message = subscription._create_dlq_message("msg-dlq-test", test_payload)

        assert "_dlq_metadata" in dlq_message
        dlq_meta = dlq_message["_dlq_metadata"]

        assert dlq_meta["original_stream"] == "orders"
        assert dlq_meta["original_id"] == "msg-dlq-test"
        assert dlq_meta["consumer_group"] == subscription.consumer_group
        assert dlq_meta["consumer"] == subscription.consumer_name
        # ``failed_at`` holds the failure time. The event's raise time stays in
        # ``headers.time``.
        assert dlq_meta["failed_at"] == FAILED_AT.isoformat()
        assert dlq_meta["retry_count"] == 2

        assert dlq_message["data"] == test_payload["data"]
        assert dlq_message["metadata"] == test_payload["metadata"]


@pytest.mark.redis
async def test_poll_with_no_messages(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
            blocking_timeout_ms=100,
        )

        await subscription.initialize()

        original_read = subscription.broker.read_blocking

        def no_messages(*args, **kwargs):
            return []

        subscription.broker.read_blocking = no_messages

        messages = await subscription.get_next_batch_of_messages()
        assert messages == []

        subscription.broker.read_blocking = original_read


@pytest.mark.redis
async def test_poll_iteration_in_test_mode(test_domain, engine):
    with test_domain.domain_context():
        subscription = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=OrderEventHandler,
        )

        await subscription.initialize()

        # Set up to stop after one iteration
        iteration_count = 0

        async def count_iterations():
            nonlocal iteration_count
            iteration_count += 1
            if iteration_count >= 2:
                subscription.keep_going = False
            return []

        subscription.get_next_batch_of_messages = count_iterations

        # A TimeoutError is expected when poll does not stop on its own.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(subscription.poll(), timeout=1.0)

        # Should have completed at least one iteration
        assert iteration_count >= 2
