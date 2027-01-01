# Redis Stream Broker

The Redis Stream broker uses Redis Streams to provide durable, ordered message streaming with consumer group support. It's ideal for production environments requiring reliable message delivery.

## Overview

Redis 5.0 added Redis Streams, an append-only log data structure built for message streaming. The Redis broker uses these features to offer:

- **Persistent message storage** with configurable retention
- **Consumer groups** for distributed processing
- **Message acknowledgment** for reliable delivery
- **Ordered message processing** within streams
- **Automatic reconnection** and connection pooling

## Installation

The Redis broker requires the `redis` Python package:

```bash
# Install Protean with Redis support
pip install "protean[redis]"

# Or install Redis package separately
pip install "redis>=8.0.0,<8.3.0"
```

## Configuration

```toml
--8<-- "adapters/broker/redis/configuration.toml"
```

`${REDIS_URL|...}` reads the URI from the `REDIS_URL` environment
variable, and uses the value after `|` when it is not set.

### Configuration Options

| Option | Default | Description |
|--------|---------|-------------|
| `provider` | Required | Must be `"redis"` for Redis Streams broker |
| `URI` | Required | Redis connection string |
| `max_connections` | Redis client default | Largest number of connections in the pool |
| `socket_timeout` | `5` | Seconds to wait when reading from a connection |
| `socket_connect_timeout` | `5` | Seconds to wait when connecting to Redis |
| `retry_on_timeout` | `false` | Retry a command when it times out |

The broker passes the four pool settings, `max_connections`, `socket_timeout`,
`socket_connect_timeout`, and `retry_on_timeout`, to the Redis client's
connection pool unchanged. Leave a setting out to use the Redis client's
default.

### Connection String Format

```
redis://[[username]:[password]@]host[:port][/database]

# Examples:
redis://localhost:6379/0  # Local Redis, database 0
redis://:password@redis.example.com:6379/1  # With password
redis://username:password@redis.example.com:6379  # With username and password
```

## Usage

The broker maps each operation to a Redis Streams command. This example needs
a running Redis server:

```python
# fragment
--8<-- "adapters/broker/redis/001/domain.py:full"
```

`ack` returns `True`, and the next `get_next` for the group returns `None`.

## Capabilities

The Redis Stream broker provides the following capabilities:

- ✅ **ORDERED_MESSAGING** - Reliable messaging with ordering guarantees within streams
- ✅ **BLOCKING_READ** - Efficient blocking reads for new messages
- ✅ **DEAD_LETTER_QUEUE** - Failed messages routed to DLQ streams for inspection and replay
- ✅ **STREAM_PARTITIONING** - Partition-per-key streams for
  [`sequential_by`](../../server/sequential-by.md)
- ✅ **STREAM_RETENTION** - Trims a stream to what every consumer group has
  acknowledged (see [Stream retention](../../server/subscription-types.md#stream-retention))

A blocking read with `timeout_ms=0` returns at once. With a positive value it waits at
most 1000 milliseconds. With a negative value the broker logs a failed read and returns
no messages.

The capabilities include:

- **Publish/subscribe** messaging
- **Consumer groups** for distributed processing
- **Message acknowledgment** (ACK/NACK) for reliable delivery
- **At-least-once delivery** guarantees
- **Message ordering** preservation within streams
- **Pending messages first**: `read()` returns this consumer's pending
  messages before new ones, oldest first. A nacked message comes back ahead
  of every new message. Pending messages can fill a whole batch, so code that
  reads and never acks gets the same messages again once `limit` or more are
  pending. A broker subscription reads this way, so it handles no
  new message while `messages_per_tick` or more are pending. A stream
  subscription reads new messages only when its consumer has none pending, so
  one pending message is enough to hold them back. With priority lanes on, a
  message pending on the backfill stream holds back new backfill messages only.
  A message pending on the primary stream holds back both streams. A message
  stays pending, for example, when the dead-letter publish keeps failing.
- **Dead letter queue management**: List, inspect, replay, and purge failed messages via
  [`protean dlq`](../../cli/data/dlq.md) CLI or the
  [Observatory dashboard](../../server/observability.md)
- **Stream retention (XTRIM)**: After each batch, a stream subscription asks
  the broker to trim the stream it read. One Lua script reads every consumer
  group's progress and trims in the same step. A group's bound is its oldest
  pending entry when it has one, and its last-delivered ID otherwise. The
  script trims with `XTRIM MINID ~` at the lowest bound, so it removes only
  entries every group has acknowledged. A stream with no consumer group is not
  trimmed, and a group at `0-0` (it has never read) blocks trimming until you
  delete it. See
  [Stream retention](../../server/subscription-types.md#stream-retention).

## Monitoring and Debugging

### Redis CLI Commands

Useful Redis commands for debugging:

```bash
# List all streams
redis-cli --scan --pattern "*"

# Get stream info
redis-cli XINFO STREAM user-events

# View consumer groups
redis-cli XINFO GROUPS user-events

# Check pending messages
redis-cli XPENDING user-events order-processor

# Read stream entries
redis-cli XRANGE user-events - + COUNT 10

# Monitor commands in real-time
redis-cli MONITOR
```

### Logging

The broker logs through the `protean.adapters.broker.redis` logger, and the
Redis client logs through the `redis` logger. Set either to `DEBUG` with the
standard `logging` module when you troubleshoot.

## Related pages

- Explore [Redis PubSub broker](./redis-pubsub.md) for simpler use cases
- Learn about [broker capabilities](./index.md#broker-capabilities) in detail
- [Write a broker adapter](../../../guides/write-an-adapter/broker.md) for another messaging system
