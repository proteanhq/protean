# Write a Broker Adapter

To add a broker adapter to Protean, you implement `BrokerPort`, register the adapter and run the broker conformance suite against it. The worked example is `DelegatingBroker`, an adapter that passes every call to the inline broker. Each member forwards its call in one statement, so you can see the shape of the adapter and replace each delegate call with a call to your messaging client.

______________________________________________________________________

## What does the adapter implement?

A broker adapter implements `BrokerPort`, a `typing.Protocol` in `protean.port.broker`. Protean's `Broker` service, which `domain.brokers[<name>]` returns, wraps the adapter. The service records the messages published inside a unit of work, retries once after a connection error and checks capabilities before it calls the adapter. Code outside the adapter calls the service.

`BrokerPort` has these members:

- `capabilities`, a property that returns the behaviours the adapter supports
- `publish`, which sends a message to a stream and returns its identifier
- `read`, which reads messages from a stream for a consumer group
- `ack` and `nack`, which mark a message as processed or as failed
- `create_group` and `consumer_groups`, which create a consumer group and list the groups
- `ping`, which reports whether the broker responds
- `health`, which returns a `BrokerHealth` record
- `get_connection`, which returns the broker's native client, or `None` when it holds none
- `reconnect`, which checks the connection and reconnects when it is broken
- `clear`, which removes every message and consumer group

`BrokerPort` gives these members defaults: `close` and `mark_subscription_owned` do nothing, `remove_stale_consumers` returns `0` and `reclaim_idle_pending` returns `{}`. Override `close` when the broker holds connections. Override the other three when the broker keeps its own limit on nacks or a pending list per consumer.

Sub-protocols of `BrokerPort` add members for optional behaviours:

- `BlockingReadPort` adds `read_blocking` and `read_blocking_streams`, which wait for a message.
- `DeadLetterQueuePort` adds `dlq_list`, `dlq_get`, `dlq_replay`, `dlq_replay_all`, `dlq_purge`, `dlq_trim` and `dlq_depth`, for the stream of messages that ran out of retries.
- `PartitioningPort` adds the partition index, lease and fenced read members that the partitioned stream consumer calls.
- `StreamRetentionPort` adds `trim`, which removes the stream entries every consumer group has acknowledged.

The constructor takes `(name, domain, config)`, where `name` is the broker's name in the domain configuration and `config` is its `[brokers.<name>]` table. The Protocol's constructor does not store them, so the adapter sets `name`, `domain` and `config` itself. Store a copy of `config`: `Domain.init()` builds a new broker only when the configuration differs from the one the adapter holds.

The [`BrokerPort` reference](https://docs.proteanhq.com/dev/api/ports/broker/index.md) lists each member's signature and what it returns or raises. [Partitioning](https://docs.proteanhq.com/dev/reference/adapters/broker/partitioning/index.md) describes the partitioned stream consumer.

## Declare capabilities

The `capabilities` property returns a `BrokerCapabilities` flag. Each flag is a behaviour, such as `ACK_NACK`: the broker records whether a consumer group processed each message. Some flags need a sub-protocol, and an adapter that declares one of them subclasses that sub-protocol. `Domain.init()` raises `ConfigurationError` when an adapter declares one of these flags and does not subclass its sub-protocol. [Capability Ports](https://docs.proteanhq.com/dev/reference/adapters/broker/#capability-ports) lists these flags and their sub-protocols.

Declare only the flags the broker supports. The conformance suite runs the tests a flag gates only when the adapter declares that flag, so a flag the broker does not support fails those tests.

The example's `capabilities` property, in the next section, returns the inline broker's flags, `RELIABLE_MESSAGING` and `DEAD_LETTER_QUEUE`. The example subclasses `DeadLetterQueuePort`, as the inline broker does. The inline broker does not declare `MESSAGE_ORDERING`, `BLOCKING_READ`, `STREAM_PARTITIONING` or `STREAM_RETENTION`, so the conformance suite skips their tests. [Broker Capabilities](https://docs.proteanhq.com/dev/reference/adapters/broker/#broker-capabilities) describes the flags and their tiers.

## Write the adapter

Protean's broker adapters live in `src/protean/adapters/broker/`, one module per broker. The class subclasses `BrokerPort`, or the sub-protocols for the flags it declares, and sets `name`, `domain` and `config` in its constructor. A broker with a client, such as Redis, builds it in the constructor and returns it from `get_connection()`. Each member keeps the signature the Port gives it. The example forwards every call to the inline broker:

```
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from protean import Domain
from protean.adapters.broker.inline import InlineBroker
from protean.infra import brokers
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
```

End the module with a typed assignment of the class to `BrokerPort`, and one to each sub-protocol it subclasses, as the built-in brokers do. When the class leaves a member abstract, mypy reports an error on these lines:

```
_PORT_CHECK: type[BrokerPort] = DelegatingBroker
_DLQ_PORT_CHECK: type[DeadLetterQueuePort] = DelegatingBroker
```

## Register it with an entry point

A `register()` function adds the adapter to the broker registry, `protean.infra.brokers`, under the name a domain configuration uses as `provider`:

```
def register() -> None:
    """Register the broker as `provider = "delegating_inline"`."""
    brokers.register("delegating_inline", f"{__name__}.DelegatingBroker")
```

Protean calls `register()` through an entry point in the `protean.brokers` group the first time it looks up a broker name. Add the entry-point line to the `[project.entry-points."protean.brokers"]` table in Protean's `pyproject.toml`:

```
[project.entry-points."protean.brokers"]
delegating_inline = "delegating_broker:register"
```

After you edit `pyproject.toml`, run `uv sync --all-extras --all-groups`. The installed package then lists the new entry point.

The example module also calls `register()` when it is imported, so a test run can load it with `-p delegating_broker`. Leave that call out of your adapter.

The Redis broker needs an optional extra, the `redis` client library. Its module imports the library at the top, so loading the entry point raises `ImportError` when the extra is not installed, and Protean skips that entry point. A domain that names the broker then fails as for any unknown name.

## Run the conformance suite

The broker conformance suite checks the adapter against the Port and against each flag it declares. Run it from a source checkout of Protean. The suite is in `tests/conformance/broker/`. The wheel that `pip install protean` fetches does not include the `tests/` folder.

```
protean test test-adapter --port broker --provider <name>
```

`<name>` is the name `register()` uses. The command prints a row for the tests that need no flag and a row for each flag the adapter declares. Each flag the adapter does not declare shows as `SKIP (not declared)`. When the broker needs a connection URI or other settings, pass `--uri` or `--config`. The suite clears the broker after each test, so point it only at a broker that holds nothing else.

The command finds the adapter through its entry point, so the adapter must be installed. The example is not installed, so its test run puts the example's folder on `PYTHONPATH` and loads the module as a pytest plugin:

```
PYTHONPATH=docs_src/guides/write-an-adapter/broker \
    python -m pytest tests/conformance/broker -p delegating_broker \
    --port broker --adapter delegating_inline
```

[Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/#cli-protean-test-test-adapter) lists every option of the command.

## Configure it in `domain.toml`

A domain selects the adapter by its registered name in a `[brokers.<name>]` table. Every domain that configures brokers has a `default` broker:

```
[brokers.default]
provider = "delegating_inline"
```

Protean passes the whole table, `provider` included, to the adapter's constructor as `config`. The adapter reads its own settings from it, such as the `URI` the Redis broker reads. [Configuration](https://docs.proteanhq.com/dev/reference/adapters/broker/#configuration) lists the options of the built-in brokers.
