import logging
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from protean import handle
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.subscription.stream_subscription import StreamSubscription


class EdgeCaseEvent(BaseEvent):
    """An event that the edge case tests feed to the subscription."""

    test_id: Identifier(required=True)
    message: String()


class EdgeCaseEventHandler(BaseEventHandler):
    """Record each EdgeCaseEvent it handles."""

    processed_events = []

    @handle(EdgeCaseEvent)
    def handle_test_event(self, event):
        self.processed_events.append(event)


@pytest.mark.redis
@pytest.mark.asyncio
class TestStreamSubscriptionEdgeCases:
    async def test_create_group_failure(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group.side_effect = Exception(
            "Consumer group creation failed"
        )
        engine.domain.brokers["default"] = mock_broker

        with (
            caplog.at_level(logging.ERROR),
            pytest.raises(Exception, match="Consumer group creation failed"),
        ):
            await subscription.initialize()

        assert (
            f"Failed to ensure consumer group {subscription.consumer_group}: "
            "Consumer group creation failed" in caplog.text
        )

    async def test_poll_exits_when_not_keep_going(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.read_blocking.return_value = []
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        subscription.keep_going = False

        with patch.object(subscription, "get_next_batch_of_messages") as mock_get_next:
            await subscription.poll()
            mock_get_next.assert_not_called()

    async def test_poll_test_mode_yields_control(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.read_blocking.return_value = [("msg-1", {"test": "data"})]
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        sleep_called = []

        async def mock_sleep(delay):
            sleep_called.append(delay)
            subscription.keep_going = False

        async def mock_process_batch(messages, stream=None):
            return len(messages)

        subscription.process_batch = mock_process_batch

        with patch("asyncio.sleep", side_effect=mock_sleep):
            await subscription.poll()

        assert 0 in sleep_called, "asyncio.sleep(0) should be called in test mode"

    async def test_get_next_batch_broker_not_initialized(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        subscription.broker = None

        with caplog.at_level(logging.ERROR):
            result = await subscription.get_next_batch_of_messages()

        assert result == []
        assert "Broker not initialized" in caplog.text

    async def test_get_next_batch_read_blocking_exception(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.read_blocking.side_effect = Exception("Read blocking failed")
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        with caplog.at_level(logging.ERROR):
            result = await subscription.get_next_batch_of_messages()

        assert result == []
        assert "Error reading messages from stream" in caplog.text
        assert "Read blocking failed" in caplog.text

    async def test_acknowledge_message_failure(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.ack.return_value = False
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        with caplog.at_level(logging.WARNING):
            result = await subscription._acknowledge_message("test-message-id")

        assert result is False
        assert "Failed to acknowledge message test-message-id" in caplog.text

    async def test_process_batch_skip_failed_deserialization(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.ack.return_value = True
        # The subscription publishes the message that fails deserialization to the DLQ.
        mock_broker.publish = MagicMock()
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        messages = [
            ("msg-1", {"invalid": "structure"}),
            (
                "msg-2",
                {
                    "metadata": {
                        "headers": {
                            "id": str(uuid4()),
                            "type": "EdgeCaseEvent",
                            "time": "2024-01-01T00:00:00Z",
                        }
                    },
                    "data": {"test_id": str(uuid4()), "message": "test"},
                },
            ),
        ]

        handle_message_calls = []

        async def mock_handle_message(handler, message, worker_id=None):
            handle_message_calls.append(message)
            return True

        engine.handle_message = mock_handle_message

        result = await subscription.process_batch(messages)

        assert len(handle_message_calls) == 1
        assert result == 1

    async def test_move_to_dlq_publish_failure(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
            enable_dlq=True,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.publish.side_effect = Exception("DLQ publish failed")
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        with caplog.at_level(logging.ERROR):
            await subscription.move_to_dlq("failed-msg-id", {"test": "data"})

        assert "Failed to move message failed-msg-id to DLQ" in caplog.text
        assert "DLQ publish failed" in caplog.text

    async def test_move_to_dlq_success(self, test_domain, caplog):
        engine = Engine(test_domain, test_mode=True)
        subscription = StreamSubscription(
            engine=engine,
            stream_category="test-stream",
            handler=EdgeCaseEventHandler,
            enable_dlq=True,
        )

        mock_broker = MagicMock()
        mock_broker._create_group = MagicMock()
        mock_broker.publish.return_value = "dlq-msg-id"
        engine.domain.brokers["default"] = mock_broker

        await subscription.initialize()

        with caplog.at_level(logging.INFO):
            await subscription.move_to_dlq("failed-msg-id", {"test": "data"})

        assert (
            "Moved message failed-msg-id to DLQ stream test-stream:dlq" in caplog.text
        )
        mock_broker.publish.assert_called_once()

        dlq_message = mock_broker.publish.call_args[0][1]
        assert "_dlq_metadata" in dlq_message
        assert dlq_message["_dlq_metadata"]["original_id"] == "failed-msg-id"
        assert dlq_message["_dlq_metadata"]["original_stream"] == "test-stream"
