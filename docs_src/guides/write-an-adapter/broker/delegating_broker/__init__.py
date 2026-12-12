# --8<-- [start:class]
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from protean import Domain
from protean.adapters.broker.inline import InlineBroker
from protean.infra.registry import brokers
from protean.port.broker import (
    BrokerCapabilities,
    BrokerHealth,
    BrokerMessage,
    BrokerPort,
    ConsumerGroupInfo,
    DeadLetterQueuePort,
    DLQEntry,
)


class DelegatingBroker(DeadLetterQueuePort):
    """A broker that hands every operation to an in-memory InlineBroker.

    Replace the delegate calls with calls to your messaging client.
    """

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        # A copy: init() builds a new broker only when its configuration
        # differs from this one
        self.config = dict(config)
        self._delegate = InlineBroker(name, domain, config)

    @property
    def capabilities(self) -> BrokerCapabilities:
        """Declare only the capabilities the broker implements."""
        return self._delegate.capabilities

    # Publishing and reading
    def publish(self, stream: str, message: dict[str, Any]) -> str:
        return self._delegate.publish(stream, message)

    def read(
        self,
        stream: str,
        consumer_group: str,
        limit: int,
        *,
        new_messages: bool = False,
    ) -> list[BrokerMessage]:
        return self._delegate.read(
            stream, consumer_group, limit, new_messages=new_messages
        )

    # Acknowledgment
    def ack(self, stream: str, message_id: str, consumer_group: str) -> bool:
        return self._delegate.ack(stream, message_id, consumer_group)

    def nack(self, stream: str, message_id: str, consumer_group: str) -> bool:
        return self._delegate.nack(stream, message_id, consumer_group)

    # Consumer groups
    def create_group(self, stream: str, consumer_group: str) -> None:
        self._delegate.create_group(stream, consumer_group)

    def consumer_groups(self) -> dict[str, ConsumerGroupInfo]:
        return self._delegate.consumer_groups()

    # Connection and health
    def ping(self) -> bool:
        return self._delegate.ping()

    def health(self) -> BrokerHealth:
        return self._delegate.health()

    def get_connection(self) -> object:
        # The inline delegate holds no client and returns None
        return self._delegate.get_connection()

    def reconnect(self) -> bool:
        return self._delegate.reconnect()

    def clear(self) -> None:
        self._delegate.clear()

    def close(self) -> None:
        self._delegate.close()

    # Subscription hooks
    def mark_subscription_owned(self, stream: str, consumer_group: str) -> None:
        self._delegate.mark_subscription_owned(stream, consumer_group)

    def remove_stale_consumers(
        self, stream: str, consumer_group: str, current_consumer: str
    ) -> int:
        return self._delegate.remove_stale_consumers(
            stream, consumer_group, current_consumer
        )

    def reclaim_idle_pending(
        self,
        stream: str,
        consumer_group: str,
        consumer_name: str | None,
        min_idle_ms: int,
    ) -> dict[str, int]:
        return self._delegate.reclaim_idle_pending(
            stream, consumer_group, consumer_name, min_idle_ms
        )

    # Dead letter queue
    def dlq_list(self, dlq_streams: list[str], limit: int = 100) -> list[DLQEntry]:
        return self._delegate.dlq_list(dlq_streams, limit)

    def dlq_get(self, dlq_stream: str, dlq_id: str) -> DLQEntry | None:
        return self._delegate.dlq_get(dlq_stream, dlq_id)

    def dlq_replay(self, dlq_stream: str, dlq_id: str, target_stream: str) -> bool:
        return self._delegate.dlq_replay(dlq_stream, dlq_id, target_stream)

    def dlq_replay_all(self, dlq_stream: str, target_stream: str) -> int:
        return self._delegate.dlq_replay_all(dlq_stream, target_stream)

    def dlq_purge(self, dlq_stream: str) -> int:
        return self._delegate.dlq_purge(dlq_stream)

    def dlq_trim(self, dlq_stream: str, older_than: datetime) -> int:
        return self._delegate.dlq_trim(dlq_stream, older_than)

    def dlq_depth(self, dlq_stream: str) -> int:
        return self._delegate.dlq_depth(dlq_stream)


# --8<-- [end:class]


# --8<-- [start:port-check]
_PORT_CHECK: type[BrokerPort] = DelegatingBroker
_DLQ_PORT_CHECK: type[DeadLetterQueuePort] = DelegatingBroker
# --8<-- [end:port-check]


# --8<-- [start:register]
def register() -> None:
    """Register the broker as `provider = "delegating_inline"`."""
    brokers.register("delegating_inline", f"{__name__}.DelegatingBroker")


# --8<-- [end:register]


# Lets a test run load the example with `-p delegating_broker`
register()
