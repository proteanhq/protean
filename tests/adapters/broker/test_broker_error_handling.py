from unittest.mock import Mock, PropertyMock, patch

import pytest

from protean.adapters.broker.inline import InlineBroker
from protean.core.subscriber import BaseSubscriber
from protean.infra.broker import Broker, is_connection_error
from protean.port.broker import BrokerCapabilities, BrokerHealth, BrokerMessage


class DummySubscriber(BaseSubscriber):
    """A subscriber that ignores every message."""

    def __call__(self, message):
        pass


class TestBrokerErrorHandling:
    def test_publish_connection_error_with_successful_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        call_count = 0

        def mock_publish(stream, message):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Connection timeout")
            return "test_id"

        with patch.object(broker._adapter, "publish", side_effect=mock_publish):
            with patch.object(broker._adapter, "reconnect", return_value=True):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    identifier = broker.publish("test_stream", {"data": "test"})

                    assert identifier == "test_id"
                    assert call_count == 2

    def test_publish_connection_error_with_failed_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "publish", side_effect=Exception("Connection timeout")
            ),
            patch.object(broker._adapter, "reconnect", return_value=False),
        ):
            with patch("protean.infra.broker.is_connection_error", return_value=True):
                with pytest.raises(Exception, match="Connection timeout"):
                    broker.publish("test_stream", {"data": "test"})

    def test_publish_non_connection_error(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter,
                "publish",
                side_effect=Exception("Non-connection error"),
            ),
            patch("protean.infra.broker.is_connection_error", return_value=False),
        ):
            with pytest.raises(Exception, match="Non-connection error"):
                broker.publish("test_stream", {"data": "test"})

    def test_health_exception_handling(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "health", side_effect=Exception("Health check failed")
            ),
            patch.object(broker, "ping", side_effect=Exception("Ping failed")),
        ):
            stats = broker.health()

            assert stats["status"] == "unhealthy"
            assert stats["connected"] is False
            assert stats["last_ping_ms"] is None
            assert stats["uptime_seconds"] == 0
            assert "error" in stats["details"]

    def test_get_next_connection_error_with_successful_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        call_count = 0

        def mock_read(stream, consumer_group, limit, *, new_messages=False):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Connection timeout")
            return [BrokerMessage("id1", {"data": "test"})]

        with patch.object(broker._adapter, "read", side_effect=mock_read):
            with patch.object(broker._adapter, "reconnect", return_value=True):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    message = broker.get_next("test_stream", "test_group")

                    assert message == ("id1", {"data": "test"})
                    assert call_count == 2

    def test_get_next_connection_error_with_failed_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "read", side_effect=Exception("Connection timeout")
            ),
            patch.object(broker._adapter, "reconnect", return_value=False),
        ):
            with patch("protean.infra.broker.is_connection_error", return_value=True):
                with pytest.raises(Exception, match="Connection timeout"):
                    broker.get_next("test_stream", "test_group")

    def test_get_next_non_connection_error(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "read", side_effect=Exception("Non-connection error")
            ),
            patch("protean.infra.broker.is_connection_error", return_value=False),
        ):
            with pytest.raises(Exception, match="Non-connection error"):
                broker.get_next("test_stream", "test_group")

    def test_read_connection_error_with_successful_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        call_count = 0

        def mock_read(stream, consumer_group, limit, *, new_messages=False):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Connection timeout")
            return [("id1", {"data": "test"})]

        with patch.object(broker._adapter, "read", side_effect=mock_read):
            with patch.object(broker._adapter, "reconnect", return_value=True):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    messages = broker.read("test_stream", "test_group", 1)

                    assert messages == [("id1", {"data": "test"})]
                    assert call_count == 2

    def test_read_connection_error_with_failed_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            broker._adapter, "read", side_effect=Exception("Connection timeout")
        ):
            with patch.object(broker._adapter, "reconnect", return_value=False):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    with pytest.raises(Exception, match="Connection timeout"):
                        broker.read("test_stream", "test_group", 1)

    def test_read_non_connection_error(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "read", side_effect=Exception("Non-connection error")
            ),
            patch("protean.infra.broker.is_connection_error", return_value=False),
        ):
            with pytest.raises(Exception, match="Non-connection error"):
                broker.read("test_stream", "test_group", 1)

    def test_ack_connection_error_with_successful_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        call_count = 0

        def mock_ack(stream, identifier, consumer_group):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Connection timeout")
            return True

        with patch.object(broker._adapter, "ack", side_effect=mock_ack):
            with patch.object(broker._adapter, "reconnect", return_value=True):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    result = broker.ack("test_stream", "test_id", "test_group")

                    assert result is True
                    assert call_count == 2

    def test_ack_connection_error_with_failed_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            broker._adapter, "ack", side_effect=Exception("Connection timeout")
        ):
            with patch.object(broker._adapter, "reconnect", return_value=False):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    with pytest.raises(Exception, match="Connection timeout"):
                        broker.ack("test_stream", "test_id", "test_group")

    def test_ack_non_connection_error(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "ack", side_effect=Exception("Non-connection error")
            ),
            patch("protean.infra.broker.is_connection_error", return_value=False),
        ):
            with pytest.raises(Exception, match="Non-connection error"):
                broker.ack("test_stream", "test_id", "test_group")

    def test_nack_connection_error_with_successful_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        call_count = 0

        def mock_nack(stream, identifier, consumer_group):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Connection timeout")
            return True

        with patch.object(broker._adapter, "nack", side_effect=mock_nack):
            with patch.object(broker._adapter, "reconnect", return_value=True):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    result = broker.nack("test_stream", "test_id", "test_group")

                    assert result is True
                    assert call_count == 2

    def test_nack_connection_error_with_failed_recovery(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            broker._adapter, "nack", side_effect=Exception("Connection timeout")
        ):
            with patch.object(broker._adapter, "reconnect", return_value=False):
                with patch(
                    "protean.infra.broker.is_connection_error", return_value=True
                ):
                    with pytest.raises(Exception, match="Connection timeout"):
                        broker.nack("test_stream", "test_id", "test_group")

    def test_nack_non_connection_error(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with (
            patch.object(
                broker._adapter, "nack", side_effect=Exception("Non-connection error")
            ),
            patch("protean.infra.broker.is_connection_error", return_value=False),
        ):
            with pytest.raises(Exception, match="Non-connection error"):
                broker.nack("test_stream", "test_id", "test_group")

    def test_publish_with_sync_processing_and_subscribers(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        test_domain.config["message_processing"] = "sync"

        subscriber_instance = Mock()
        subscriber_class = Mock()
        subscriber_class.return_value = subscriber_instance
        subscriber_class.__name__ = "TestSubscriber"
        subscriber_class.meta_ = Mock()
        subscriber_class.meta_.stream = "test_stream"
        subscriber_class.meta_.idempotent = False

        broker.register(subscriber_class)

        with patch.object(broker._adapter, "publish", return_value="test_id"):
            identifier = broker.publish("test_stream", {"data": "test"})

            assert identifier == "test_id"
            subscriber_class.assert_called_once()
            subscriber_instance.assert_called_once_with({"data": "test"})

    def test_get_next_with_unsupported_capability(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            InlineBroker,
            "capabilities",
            new_callable=PropertyMock,
            return_value=BrokerCapabilities(0),
        ):
            result = broker.get_next("test_stream", "test_group")

            assert result is None

    def test_read_with_unsupported_capability(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            InlineBroker,
            "capabilities",
            new_callable=PropertyMock,
            return_value=BrokerCapabilities(0),
        ):
            result = broker.read("test_stream", "test_group", 5)

            assert result == []

    def test_ack_with_unsupported_capability(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            InlineBroker,
            "capabilities",
            new_callable=PropertyMock,
            return_value=BrokerCapabilities(0),
        ):
            result = broker.ack("test_stream", "test_id", "test_group")

            assert result is False

    def test_nack_with_unsupported_capability(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            InlineBroker,
            "capabilities",
            new_callable=PropertyMock,
            return_value=BrokerCapabilities(0),
        ):
            result = broker.nack("test_stream", "test_id", "test_group")

            assert result is False

    def test_health_with_degraded_status(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(broker, "ping", return_value=True):
            with patch.object(
                broker._adapter, "health", return_value=BrokerHealth(healthy=False)
            ):
                stats = broker.health()

                assert stats["status"] == "degraded"
                assert stats["connected"] is True
                assert stats["details"]["healthy"] is False

    def test_health_with_ping_success_but_no_ping_time(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        broker._last_ping_time = None

        with patch.object(broker, "ping", return_value=True):
            stats = broker.health()

            assert stats["status"] == "healthy"
            assert stats["connected"] is True
            assert stats["last_ping_ms"] is None

    def test_publish_with_async_processing_no_subscribers(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        test_domain.config["message_processing"] = "async"

        with patch.object(broker._adapter, "publish", return_value="test_id"):
            identifier = broker.publish("test_stream", {"data": "test"})

            assert identifier == "test_id"

    def test_ping_exception_handling(self, test_domain):
        broker = Broker(InlineBroker("test_broker", test_domain, {}))

        with patch.object(
            broker._adapter, "ping", side_effect=Exception("Ping failed")
        ):
            result = broker.ping()

            assert result is False
            assert broker._last_ping_time is None
            assert broker._last_ping_success is False

    def test_is_connection_error_detection(self):
        connection_errors = [
            Exception("Connection timeout"),
            Exception("Connection refused"),
            Exception("Network unreachable"),
            Exception("Timed out"),
            Exception("Socket error"),
            Exception("Broken pipe"),
            Exception("Connection reset"),
        ]

        for error in connection_errors:
            assert is_connection_error(error) is True

        non_connection_errors = [
            Exception("Authentication failed"),
            Exception("Permission denied"),
            Exception("Invalid format"),
            Exception("Something else"),
        ]

        for error in non_connection_errors:
            assert is_connection_error(error) is False
