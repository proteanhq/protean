# Brokers

Brokers enable asynchronous message passing between different parts of your system and external services. They decouple message producers from consumers, allowing for scalable, resilient architectures.

## Overview

The Broker port in Protean provides a unified interface for different message broker implementations. Each broker adapter implements this interface while providing access to the unique features of the underlying technology.

!!!note
    Protean internally uses an Event Store for domain events and commands within a bounded context. Brokers are primarily used for integration between different systems and for publishing messages to external consumers.

## Available Brokers

Protean includes several broker adapters:

### Inline Broker

The `inline` broker processes messages synchronously within the same process. It's ideal for development, testing, and simple applications that don't require distributed messaging.

- **Use cases**: Development, testing, small applications
- **Capabilities**: Basic pub/sub, simple queuing, reliable messaging
- **No external dependencies required**

### Redis Stream Broker

The `redis` broker uses Redis Streams for durable message streaming with consumer groups support.

- **Use cases**: Production environments requiring reliable message delivery
- **Capabilities**: Consumer groups, message acknowledgment, ordered delivery
- **Requires**: Redis 5.0+

### Redis PubSub Broker

The `redis_pubsub` broker uses Redis Lists for simple queuing with basic consumer group support.

- **Use cases**: Simple message distribution, development environments
- **Capabilities**: Simple queuing with position tracking
- **Requires**: Redis 2.0+

## Configuration

Brokers are configured in your domain configuration file (`.domain.toml`,
`domain.toml`, or `pyproject.toml` under `[tool.protean]`). See
[Configuration files](../../configuration/index.md#configuration-files) for
how Protean finds the file.

```toml
--8<-- "adapters/broker/index/multiple_brokers.toml"
```

See [Environment variables](../../configuration/index.md#environment-variables)
for the `${NAME|default}` syntax. The two defaults pick a separate Redis
database for each broker. When `REDIS_URL` is set, both brokers connect to the
URI it holds.

Each broker configuration must specify:

- `provider`: The broker adapter to use (`inline`, `redis`, `redis_pubsub`, or custom)
- Additional provider-specific options (like `URI` for Redis brokers)

Protean uses the `default` broker unless an element names another one. When
the file defines no `default` broker, Protean provides one that uses the
inline provider.

## Broker Capabilities

Brokers in Protean declare their capabilities through a capability-based system. This allows you to understand what features each broker supports and write code that adapts to available capabilities.

### Capability Tiers

Brokers are organized into capability tiers, each building upon the previous:

1. **BASIC_PUBSUB**: Fire-and-forget message publishing
2. **SIMPLE_QUEUING**: Basic pub/sub + consumer groups
3. **RELIABLE_MESSAGING**: Simple queuing + acknowledgment/rejection
4. **ORDERED_MESSAGING**: Reliable messaging + message ordering
5. **ENTERPRISE_STREAMING**: Full features including DLQ, partitioning, stream retention and blocking reads. A broker that declares it subclasses each sub-protocol in [Capability Ports](#capability-ports)

### Capability Ports

A broker adapter implements `BrokerPort`. Some flags need a sub-protocol of
`BrokerPort`, and a broker that declares one of them subclasses that
sub-protocol. `Domain.init()` raises `ConfigurationError` when a broker
declares one of these flags and does not subclass its sub-protocol. The
sub-protocols are in `protean.port.broker`.

| Flag | Sub-protocol |
|------|--------------|
| `BLOCKING_READ` | `BlockingReadPort` |
| `DEAD_LETTER_QUEUE` | `DeadLetterQueuePort` |
| `STREAM_PARTITIONING` | `PartitioningPort` |
| `STREAM_RETENTION` | `StreamRetentionPort` |

### Checking Capabilities

You can check broker capabilities at runtime:

```python
--8<-- "adapters/broker/index/001/domain.py:full"
```

## Basic Usage

### Consuming Messages

Messages are typically consumed through Subscribers. A subscriber is a class
with a `__call__` method that receives the message as a dict. Register
subscribers before you initialize the domain.

By default, a published message waits for the
[server](../../../guides/server/index.md), which reads messages from the brokers and
passes them to subscribers. With `message_processing = "sync"`, the inline broker delivers each
message to its subscribers as soon as it is published. The examples on this
page use that setting:

```python
--8<-- "adapters/broker/index/002/domain.py:subscriber"
```

### Publishing Messages

```python
--8<-- "adapters/broker/index/002/domain.py:publish"
```

After the first publish, the subscriber above has recorded
`user@example.com`.

## Error Handling

`publish` rejects an empty message with a `ValidationError` before it reaches
the broker:

```python
--8<-- "adapters/broker/index/002/domain.py:errors"
```

Here `error` is `{"message": ["Message cannot be empty"]}`.

When the broker's client library raises a connection error in `publish`, `read`,
`get_next`, `ack`, `nack`, `read_blocking` or `read_blocking_streams`, Protean
tries to reconnect. If it reconnects, it retries the operation once. If it cannot
reconnect, or the retry fails, Protean raises the client library's error (for
Redis, a `redis.exceptions.ConnectionError`).

The reconnect and retry behavior covers only the errors that reach Protean. An
adapter can catch errors itself: the Redis broker's `get_next`, `ack` and
`nack` log any error and return `None` or `False`. Inside a Unit of Work,
`publish` does not contact the broker at all. It records the message, which is
sent when the Unit of Work commits.

## Native client

`domain.brokers[name].get_connection()` returns the Redis client on the two Redis
brokers, and `None` on the inline broker. `domain.brokers.close()` closes every
broker.

## Dead-letter queues

On a broker that declares `DEAD_LETTER_QUEUE`, the `Broker` service reads and
changes the entries of a `{stream}:dlq` stream. An entry's `dlq_id` is its ID on
the DLQ stream, and `original_id` is the ID of the message that failed.

| Method | Effect |
|--------|--------|
| `dlq_list(dlq_streams, limit=100)` | Return the entries |
| `dlq_get(dlq_stream, dlq_id)` | Return one entry, or `None` |
| `dlq_replay(dlq_stream, dlq_id, target_stream)` | Publish the message to `target_stream` and remove the entry |
| `dlq_replay_all(dlq_stream, target_stream)` | Replay every entry, and return how many |
| `dlq_purge(dlq_stream)` | Remove every entry, and return how many |
| `dlq_trim(dlq_stream, older_than)` | Remove the entries older than `older_than`, and return how many. The Redis Streams broker counts from the time the entry joined the DLQ stream, and the inline broker from the time the message failed. Raises `TypeError` when `older_than` is not a `datetime`, and `ValueError` when it has no time zone |
| `dlq_depth(dlq_stream)` | Return the number of entries |

On the Redis Streams broker, a call on a missing stream or with a malformed `dlq_id`
returns an empty list, `None`, `False` or `0`. Any other Redis error reaches the caller,
with one exception: on a `ResponseError`, `dlq_trim` logs a warning and returns `0`.

## Health Checks

Monitor broker health and connectivity. `health()` returns a dict with
`status` (`"healthy"`, `"degraded"` or `"unhealthy"`), `connected`,
`last_ping_ms`, `uptime_seconds` and a broker-specific `details` dict:

```python
--8<-- "adapters/broker/index/002/domain.py:health"
```

## Operating guidance

1. **Check capabilities before using features**: Not all brokers support all features

2. **Handle broker failures gracefully**: Implement retry logic and circuit breakers

3. **Use appropriate brokers for different concerns**:

    - Inline for tests
    - Redis PubSub for notifications
    - Redis Streams for reliable event processing

4. **Monitor broker health**: Set up alerts for connection failures and high queue depths

5. **Consider message size limits**: Different brokers have different message size constraints

## Adapter registry

Brokers register themselves through Python
[entry points](https://packaging.python.org/en/latest/specifications/entry-points/)
under the `protean.brokers` group. This means third-party broker packages can
be pip-installed and automatically discovered by Protean.

Protean's built-in brokers are registered in `pyproject.toml`:

```toml
# fragment
[project.entry-points."protean.brokers"]
inline = "protean.adapters.broker.inline:register"
redis = "protean.adapters.broker.redis:register"
redis_pubsub = "protean.adapters.broker.redis_pubsub:register"
```

Each entry point maps a broker name to a `register()` function. The function
is called on first access and registers the broker class path with
`protean.infra.brokers`, the `AdapterRegistry` for brokers. When
the `redis` package is not installed, the Redis broker modules fail to import,
and Protean skips those brokers without an error.

Protean skips a plugin that fails to load. It logs an `ImportError` at DEBUG. For any other
error it logs a WARNING that names the plugin.

A broker added to Protean registers the same way.
[Write a Broker Adapter](../../../guides/write-an-adapter/broker.md) shows the
steps.

## Related pages

- [Configure specific brokers](./inline.md) for your use case
- [Write a broker adapter](../../../guides/write-an-adapter/broker.md) for another messaging system
- Learn about [subscribers and message processing](../../../guides/consume-state/subscribers.md)
