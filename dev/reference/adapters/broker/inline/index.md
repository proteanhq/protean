# Inline Broker

The Inline broker is an in-memory message broker that keeps messages within the same process. With `message_processing = "sync"`, it delivers each message to its subscribers as soon as it is published. It's the default broker in Protean and requires no external dependencies.

## Overview

The Inline broker is designed for:

- **Development environments** where simplicity is key
- **Testing scenarios** where deterministic behavior is required
- **Small applications** that don't need distributed messaging
- **Prototyping** when you want to defer technology decisions

The Inline broker maintains messages in memory using Python data structures:

- Messages are stored in dictionaries keyed by stream name
- Consumer groups track message processing state
- All data is lost when the process terminates

## Configuration

```
[brokers.default]
provider = "inline"

# Optional configuration for retry behavior
max_retries = 3  # Maximum retry attempts for failed messages
retry_delay = 1.0  # Initial retry delay in seconds
backoff_multiplier = 2.0  # Exponential backoff multiplier
message_timeout = 300.0  # Message timeout in seconds (5 minutes default)
enable_dlq = true  # Enable dead letter queue for failed messages
```

### Configuration Options

| Option               | Default  | Description                                |
| -------------------- | -------- | ------------------------------------------ |
| `provider`           | Required | Must be `"inline"` for Inline broker       |
| `max_retries`        | `3`      | Maximum retry attempts for failed messages |
| `retry_delay`        | `1.0`    | Initial retry delay in seconds             |
| `backoff_multiplier` | `2.0`    | Multiplier for exponential backoff         |
| `message_timeout`    | `300.0`  | Timeout for message processing (seconds)   |
| `enable_dlq`         | `true`   | Enable dead letter queue                   |

## Capabilities

The Inline broker supports the following capabilities:

- ✅ **BASIC_PUBSUB** - Fire-and-forget message publishing
- ✅ **SIMPLE_QUEUING** - Consumer groups for message distribution
- ✅ **RELIABLE_MESSAGING** - Message acknowledgment and rejection
- ✅ **DEAD_LETTER_QUEUE** - Failed messages routed to DLQ for inspection and replay
- ❌ **ORDERED_MESSAGING** - Not supported
- ❌ **ENTERPRISE_STREAMING** - Not supported

## Usage Examples

### Basic Publishing and Subscribing

A subscriber is a class with a `__call__` method that receives each message as a dict:

```
from protean import Domain, Subscriber

domain = Domain(name="Users")
domain.config["brokers"] = {"default": {"provider": "inline"}}

# Call subscribers in the publishing process, as soon as a message is published
domain.config["message_processing"] = "sync"

created: list[str] = []


# Subscribing to messages
class UserEventSubscriber(Subscriber, stream="user-events"):
    def __call__(self, payload: dict) -> None:
        if payload["type"] == "user.created":
            print(f"User created: {payload['name']}")
            created.append(payload["user_id"])


# Register subscribers before initializing the domain
domain.init()

with domain.domain_context():
    # Publishing messages
    domain.brokers.publish(
        stream="user-events",
        message={"type": "user.created", "user_id": "123", "name": "John Doe"},
    )
```

The subscriber prints `User created: John Doe`.

### Testing with Inline Broker

The Inline broker is ideal for testing as it provides deterministic, synchronous behavior. Use Protean's `DomainFixture` to set up and tear down the domain in your tests:

```
import pytest

from protean import Domain, Subscriber
from protean.integrations.pytest import DomainFixture

testing_domain = Domain(name="InlineTesting")
testing_domain.config["brokers"] = {"default": {"provider": "inline"}}
testing_domain.config["message_processing"] = "sync"

# Track processed messages
processed: list[dict] = []


class RecordingSubscriber(Subscriber, stream="test-stream"):
    def __call__(self, payload: dict) -> None:
        processed.append(payload)


@pytest.fixture(scope="session")
def app_fixture():
    fixture = DomainFixture(testing_domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield


def test_message_processing():
    # Publish a message
    testing_domain.brokers.publish(
        stream="test-stream",
        message={"type": "test.event", "data": "test"},
    )

    # Message is processed synchronously
    assert len(processed) == 1
    assert processed[0]["data"] == "test"
```

### Consumer Groups

Consumer groups read a stream independently. Each group receives every message, and within a group each message is handed out once:

```
# fragment
with domain.domain_context():
    broker = domain.brokers["default"]
    broker.publish("orders", {"type": "order.created", "order_id": "A1"})

    # Each consumer group receives every message on the stream
    for_billing = broker.get_next("orders", "billing")
    for_shipping = broker.get_next("orders", "shipping")

    # Within one group, each message is handed out once. Acknowledge it when done.
    # get_next() returns None when the group has no message to read.
    if for_billing is not None:
        broker.ack("orders", for_billing.id, "billing")
    if for_shipping is not None:
        broker.ack("orders", for_shipping.id, "shipping")
```

## Limitations

- **No Persistence**
  - Messages are lost on process restart
  - No durability guarantees
  - Cannot recover from crashes
- **No Distribution**
  - Cannot scale across multiple processes
  - All processing happens in the same Python process
  - Safe to call from several threads of the same process
  - Not suitable for high-throughput scenarios
- **No Ordering Guarantees**
  - Messages may be processed out of order
  - No support for partitioned delivery
  - Cannot ensure strict message sequencing
- **Limited Error Recovery**
  - Basic retry support with configurable max retries
  - Dead letter queue stores failed messages on the `{stream}:dlq` stream, in memory (lost on restart); `health()` counts them and `dlq_trim` removes them
  - DLQ messages can be listed, inspected, replayed, and purged via [`protean dlq`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md) CLI or the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/server/observability/index.md)

## Migration Path

The Inline broker is designed to be easily replaced with production-ready brokers:

```
# Development configuration
[dev.brokers.default]
provider = "inline"

# Production configuration (same code works)
[prod.brokers.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/0}"
```

`${REDIS_URL|...}` reads the URI from the `REDIS_URL` environment variable, and uses the value after `|` when it is not set.

Your application code remains unchanged when switching brokers, as long as you:

1. Only use capabilities supported by both brokers
1. Catch the errors specific to each broker
1. Test with the production broker before deployment

## Related pages

- Learn about [Redis broker](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/index.md) for production use
- Understand [broker capabilities](https://docs.proteanhq.com/dev/reference/adapters/broker/#broker-capabilities) in detail
- [Write a broker adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md) for another messaging system
