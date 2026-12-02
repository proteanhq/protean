import pytest

from protean.port.broker import BrokerCapabilities


@pytest.mark.redis
class TestRedisBrokerCapabilities:
    def test_capabilities(self, broker):
        expected_caps = (
            BrokerCapabilities.ORDERED_MESSAGING
            | BrokerCapabilities.BLOCKING_READ
            | BrokerCapabilities.DEAD_LETTER_QUEUE
            # Partition-per-key streams come from the partition design decision (ADR-0028).
            | BrokerCapabilities.STREAM_PARTITIONING
            | BrokerCapabilities.STREAM_RETENTION
        )
        assert broker.capabilities == expected_caps

        assert BrokerCapabilities.PUBLISH in broker.capabilities
        assert BrokerCapabilities.SUBSCRIBE in broker.capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS in broker.capabilities
        assert BrokerCapabilities.ACK_NACK in broker.capabilities
        assert BrokerCapabilities.DELIVERY_GUARANTEES in broker.capabilities
        assert BrokerCapabilities.MESSAGE_ORDERING in broker.capabilities
        assert BrokerCapabilities.BLOCKING_READ in broker.capabilities
        assert BrokerCapabilities.DEAD_LETTER_QUEUE in broker.capabilities
        assert BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities
        assert BrokerCapabilities.STREAM_RETENTION in broker.capabilities
        assert expected_caps in broker.capabilities

        assert BrokerCapabilities.ENTERPRISE_STREAMING in broker.capabilities

        assert bool(broker.capabilities & BrokerCapabilities.MESSAGE_ORDERING)
        assert bool(
            broker.capabilities
            & (BrokerCapabilities.BLOCKING_READ | BrokerCapabilities.STREAM_RETENTION)
        )
