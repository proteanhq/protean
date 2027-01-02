# Subscription configuration

Protean provides a flexible configuration system for subscriptions that allows you to configure settings at multiple levels. Configuration follows a priority hierarchy, with more specific settings overriding general ones.

## Configuration priority hierarchy

Configuration is resolved using this priority order (highest to lowest):

1. **Handler class keyword `subscription_config`**: Explicit configuration dict on handler
1. **Handler class keyword `subscription_type`**: Type specified on handler
1. **Handler class keyword `subscription_profile`**: Profile specified on handler
1. **Server config handler-specific**: `server.subscriptions.HandlerName`
1. **Server config defaults**: `server.default_subscription_type`, `server.messages_per_tick`, `server.tick_interval`, the `[server.stream_subscription]` settings and `server.event_store_subscription.position_update_interval`
1. **Server default profile**: The profile that `server.default_subscription_profile` names, used only when no higher level names a profile
1. **Hardcoded defaults**: Built-in fallback values

## Configuration profiles

Profiles provide pre-configured settings optimized for common scenarios. Using profiles simplifies configuration while still allowing overrides.

### Available profiles

| Profile      | Type        | Description                                 |
| ------------ | ----------- | ------------------------------------------- |
| `production` | Stream      | High throughput with reliability guarantees |
| `fast`       | Stream      | Low-latency processing                      |
| `batch`      | Stream      | High-volume batch processing                |
| `debug`      | Stream      | Development and debugging                   |
| `projection` | Event Store | Building read models                        |

### Profile defaults

#### `production` profile

Optimized for production workloads with reliability guarantees:

```
{
    "subscription_type": "stream",
    "messages_per_tick": 100,
    "tick_interval": 0,
    "blocking_timeout_ms": 5000,
    "max_retries": 3,
    "retry_delay_seconds": 1,
    "enable_dlq": True,
    "position_update_interval": 10,
    "circuit_breaker_threshold": 10,
    "circuit_breaker_reset_seconds": 60,
}
```

#### `fast` profile

Optimized for low-latency processing:

```
{
    "subscription_type": "stream",
    "messages_per_tick": 10,
    "tick_interval": 0,
    "blocking_timeout_ms": 100,
    "max_retries": 2,
    "retry_delay_seconds": 0,
    "enable_dlq": True,
    "position_update_interval": 5,
    "circuit_breaker_threshold": 10,
    "circuit_breaker_reset_seconds": 60,
}
```

#### `batch` profile

Optimized for high-throughput batch processing:

```
{
    "subscription_type": "stream",
    "messages_per_tick": 500,
    "tick_interval": 0,
    "blocking_timeout_ms": 10000,
    "max_retries": 5,
    "retry_delay_seconds": 2,
    "enable_dlq": True,
    "position_update_interval": 50,
    "circuit_breaker_threshold": 10,
    "circuit_breaker_reset_seconds": 60,
}
```

#### `debug` profile

Optimized for development and debugging:

```
{
    "subscription_type": "stream",
    "messages_per_tick": 1,
    "tick_interval": 1,
    "blocking_timeout_ms": 1000,
    "max_retries": 1,
    "retry_delay_seconds": 0,
    "enable_dlq": False,
    "position_update_interval": 1,
    "circuit_breaker_threshold": 10,
    "circuit_breaker_reset_seconds": 60,
}
```

#### `projection` profile

Optimized for building read models:

```
{
    "subscription_type": "event_store",
    "messages_per_tick": 100,
    "tick_interval": 0,
    "position_update_interval": 10,
    "enable_dlq": False,  # Not supported for event_store
}
```

### Custom profiles

When the built-in profiles don't match your workload, define your own named profiles under `[server.profiles.<name>]` in `domain.toml`. A custom profile is a set of subscription config overrides. Once defined, its name is usable anywhere a built-in name is: `default_subscription_profile`, a per-handler `profile`, or a handler's `subscription_profile` class keyword.

```
[server.profiles.myfast]
inherits = "fast"        # optional: base on a built-in profile
messages_per_tick = 25   # override one (or more) of the inherited fields
```

```
[server.subscriptions.NotificationHandler]
profile = "myfast"
```

**Inheritance.** With `inherits = "<built-in>"`, the profile starts from that built-in's defaults and applies your overrides on top. A custom profile inherits one level only, from a built-in base, so it cannot inherit from another custom profile and no inheritance cycle can occur. Without `inherits`, the profile starts from the framework's hardcoded defaults.

**Allowed fields.** A custom profile may set `inherits` plus any of the standard profile fields: `subscription_type`, `messages_per_tick`, `tick_interval`, `blocking_timeout_ms`, `max_retries`, `retry_delay_seconds`, `enable_dlq`, `position_update_interval`, `origin_stream`, `circuit_breaker_threshold`, `circuit_breaker_reset_seconds`.

**Validation** is fail-fast, a `ConfigurationError` is raised when the profiles are first resolved if a custom profile:

- reuses a built-in name (`production`, `fast`, `batch`, `debug`, `projection` are reserved),
- sets a field that isn't in the allowed list above, or
- `inherits` from anything other than a built-in profile.

**Precedence is unchanged.** A custom profile name takes the priority of the level that names it in the [priority hierarchy](#configuration-priority-hierarchy), exactly like a built-in. When you set a field explicitly at the same level as the profile, your value still overrides the profile's default.

**Caveat for `default_subscription_profile`.** A profile named there resolves at priority 6, which is *below* the server-level defaults at priority 5 (`default_subscription_type`, `messages_per_tick`, `tick_interval`, and the `[server.stream_subscription]` / `[server.event_store_subscription]` blocks). When a server-level default sets a field, it overwrites the profile's value. Protean's built-in configuration sets most of these fields even when `domain.toml` does not. As a result, `default_subscription_profile` sets only the fields the server-level defaults leave unset, such as `circuit_breaker_threshold`. Every built-in profile has the same values as the hardcoded defaults for those fields, so a built-in profile named there changes nothing. To apply a whole profile, name it at a higher level: a per-handler `profile` (priority 4) or a handler's `subscription_profile` class keyword (priority 3). Built-in and custom profiles behave the same way here.

## Configuration options reference

Each default below is the value a handler gets in a domain with no `[server]` settings and no profile. One exception: `enable_dlq` defaults to true, but such a domain resolves to the `event_store` subscription type, and the engine turns `enable_dlq` off for that type.

### Common options

| Option              | Type   | Default         | Description                                      |
| ------------------- | ------ | --------------- | ------------------------------------------------ |
| `subscription_type` | string | `"event_store"` | Subscription type: `"stream"` or `"event_store"` |
| `messages_per_tick` | int    | 100             | Messages to process per batch                    |
| `tick_interval`     | int    | 0               | Seconds between polling cycles                   |

### StreamSubscription options

| Option                          | Type  | Default | Description                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------- | ----- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `blocking_timeout_ms`           | int   | 100     | Longest wait of an idle blocking read, in milliseconds. Must be positive. The Redis broker waits at most 1000 ms per read. A read returns as soon as a message arrives, so the value does not affect latency. With priority lanes on, the Redis broker waits on the primary and the backfill stream at once, and a message on either one ends the wait |
| `max_retries`                   | int   | 3       | Attempts before moving to DLQ, the first included                                                                                                                                                                                                                                                                                                      |
| `retry_delay_seconds`           | float | 1       | Delay between retries                                                                                                                                                                                                                                                                                                                                  |
| `enable_dlq`                    | bool  | true    | Enable dead letter queue. Always off for an `event_store` subscription                                                                                                                                                                                                                                                                                 |
| `dlq_retention_hours`           | int   | None    | inherit                                                                                                                                                                                                                                                                                                                                                |
| `dlq_alert_threshold`           | int   | None    | inherit                                                                                                                                                                                                                                                                                                                                                |
| `circuit_breaker_threshold`     | int   | 10      | Consecutive handler failures that trip the circuit breaker OPEN                                                                                                                                                                                                                                                                                        |
| `circuit_breaker_reset_seconds` | float | 60      | Seconds an OPEN breaker waits before a single HALF_OPEN probe. Must be > 0 and finite (`inf`/`nan` are rejected)                                                                                                                                                                                                                                       |

Set these options for the whole domain under `[server.stream_subscription]`, except the two `dlq_` overrides, whose domain-wide values are in `[server.dlq]`. For one event handler, projector or process manager, set them under `[server.subscriptions.<HandlerName>]` or in the handler's `subscription_config` keyword. See [Configuration Methods](#configuration-methods).

The command handlers of one stream category share a subscription. It takes its settings, such as `subscription_type`, from the first handler registered. A `[server.subscriptions.<HandlerName>]` block named after a command handler does not change that subscription.

See [Server Hardening → Circuit breaker](https://docs.proteanhq.com/dev/reference/server/hardening/#circuit-breaker) for the state machine, the metric, and the trace events. See [Tuning subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/index.md) for how to choose values for the subscription options on this page.

### EventStoreSubscription options

| Option                     | Type   | Default | Description                      |
| -------------------------- | ------ | ------- | -------------------------------- |
| `position_update_interval` | int    | 10      | Messages between position writes |
| `origin_stream`            | string | None    | Filter by origin stream category |

The settings below apply to every event-store subscription in the domain. Set them under `[server.event_store_subscription]` in `domain.toml`. A handler or a profile cannot override them.

| Option                      | Type  | Default | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| --------------------------- | ----- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `max_retries`               | int   | 3       | Recovery retries after the first failure, before the position is marked exhausted                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `retry_delay_seconds`       | float | 1       | Delay before each recovery retry                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `enable_recovery`           | bool  | true    | Record failed positions and retry them on a recovery pass. When `false`, a failed message is not retried                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `recovery_interval_seconds` | float | 30      | Shortest time between two recovery passes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `gap_timeout_seconds`       | float | 5       | How long a subscription to `$all` waits at a missing global position before it moves past it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `max_tick_interval`         | float | 1       | Longest wait, in seconds, between reads while a subscription finds no new messages. `0` keeps the wait at `tick_interval`. A value above 0 and below `tick_interval` is ignored with a `subscription.max_tick_interval_ignored` warning. When the domain does not set it and `tick_interval` is above 1, the wait stays at `tick_interval`. A value that is not a finite number of 0 or more is ignored with a `subscription.max_tick_interval_invalid` warning, and the default applies. See [how the wait grows](https://docs.proteanhq.com/dev/reference/server/subscription-types/#eventstore-idle-backoff) |

An event-store subscription never reads `enable_dlq`. A position that uses up its retries stays in the event store, where [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) lists it.

### BrokerSubscription options

A broker subscription feeds a subscriber. Set its options under `[server.broker_subscription]` in `domain.toml`. They apply to every subscriber in the domain, and a subscriber cannot override them.

| Option                | Type  | Default | Description                                                                                             |
| --------------------- | ----- | ------- | ------------------------------------------------------------------------------------------------------- |
| `max_retries`         | int   | 3       | Attempts before moving to DLQ, the first included                                                       |
| `retry_delay_seconds` | float | 1       | Delay between retries                                                                                   |
| `enable_dlq`          | bool  | true    | Move a message that uses up its attempts to the dead letter queue. When `false`, the message is dropped |

## Configuration methods

### 1. Handler class keywords

The examples on this page use this model:

```
class Order(Aggregate):
    total: float | None = None


class OrderCreated(Event, part_of=Order):
    order_id: str


class OrderShipped(Event, part_of=Order):
    order_id: str


class Notification(Aggregate):
    message: str | None = None


class Inventory(Aggregate):
    sku: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    total: float | None = None
```

Configure directly as class keywords on the handler:

```
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 50,
        "enable_dlq": True,
    },
):
    @handle(OrderCreated)
    def handle_order_created(self, event): ...
```

Under asynchronous processing, a handler with a stream subscription needs the [outbox](https://docs.proteanhq.com/dev/reference/configuration/#outbox) on:

```
domain.config["outbox"]["enabled"] = True
```

The options combine with priority:

1. `subscription_config` values override everything
1. `subscription_type` sets the subscription type, even when the profile names another type
1. `subscription_profile` provides base defaults

`Domain.init()` logs a warning for a `subscription_config` key that is not an option on this page. The key has no effect.

### 2. Domain configuration file

Configure in `domain.toml`:

```
[outbox]
enabled = true

[server]
# Default settings for all handlers
default_subscription_type = "stream"
default_subscription_profile = "production"
messages_per_tick = 100

# StreamSubscription example values
[server.stream_subscription]
blocking_timeout_ms = 5000
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
circuit_breaker_threshold = 10
circuit_breaker_reset_seconds = 60

# EventStoreSubscription example values
[server.event_store_subscription]
position_update_interval = 10
max_retries = 3
retry_delay_seconds = 1
enable_recovery = true
recovery_interval_seconds = 30
gap_timeout_seconds = 5  # $all subscriptions: hold at a global_position gap this long before abandoning it
max_tick_interval = 1  # longest idle wait between reads; 0 turns the idle backoff off

# BrokerSubscription example values
[server.broker_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true

# Version conflict auto-retry
[server.version_retry]
enabled = true
max_retries = 3
base_delay_seconds = 0.05
max_delay_seconds = 1.0

# Handler-specific overrides
[server.subscriptions.OrderEventHandler]
profile = "fast"
messages_per_tick = 50

[server.subscriptions.InventoryProjector]
subscription_type = "event_store"
profile = "projection"
```

### 3. Environment-specific configuration

Use environment sections for different deployment environments. Protean picks the section that matches `PROTEAN_ENV` and merges it into the base `[server]` settings:

```
# Development defaults
[server]
default_subscription_type = "event_store"

# Production overrides
[prod.outbox]
enabled = true

[prod.server]
default_subscription_type = "stream"
messages_per_tick = 200

[prod.server.stream_subscription]
max_retries = 5
enable_dlq = true

# Staging overrides
[staging.outbox]
enabled = true

[staging.server]
default_subscription_type = "stream"
messages_per_tick = 50
```

To use a different profile per environment, name it per handler under `[server.subscriptions.<Handler>]` in the environment section. `default_subscription_profile` has a lower priority than the server-level defaults, so it sets few fields (see the [caveat](#custom-profiles)).

## Configuration examples

### Example 1: Production event handler

A handler with production settings and custom batch size:

```
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 200,  # Higher throughput
    },
): ...
```

Resolved configuration:

```
{
    "subscription_type": "stream",  # From profile
    "messages_per_tick": 200,  # From subscription_config (override)
    "blocking_timeout_ms": 5000,  # From profile
    "max_retries": 3,  # From profile
    "retry_delay_seconds": 1,  # From profile
    "enable_dlq": True,  # From profile
}
```

### Example 2: Low-latency handler

A handler optimized for fast processing:

```
class NotificationEventHandler(
    EventHandler,
    part_of=Notification,
    subscription_profile="fast",
): ...
```

Resolved configuration:

```
{
    "subscription_type": "stream",
    "messages_per_tick": 10,
    "blocking_timeout_ms": 100,  # Short timeout for quick response
    "max_retries": 2,
    "retry_delay_seconds": 0,  # No delay between retries
    "enable_dlq": True,
}
```

### Example 3: Projection handler

A projector using EventStoreSubscription:

```
class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order, Inventory],
    subscription_profile="projection",
): ...
```

Resolved configuration:

```
{
    "subscription_type": "event_store",  # Direct event store access
    "messages_per_tick": 100,
    "tick_interval": 0,
    "position_update_interval": 10,
    "enable_dlq": False,  # Not supported
}
```

### Example 4: Mixed configuration

Combining domain config with handler config. The handler's server config names the profile, so the profile takes priority over the server-level defaults (see the [caveat](#custom-profiles) on `default_subscription_profile`):

```
# domain.toml
[server.subscriptions.SpecialHandler]
profile = "production"
messages_per_tick = 500
max_retries = 10
```

```
class SpecialHandler(
    EventHandler,
    part_of=Order,
    subscription_config={
        "enable_dlq": False,  # Highest priority - overrides everything
    },
): ...
```

Resolved configuration:

```
{
    "subscription_type": "stream",  # From profile (via server.subscriptions.SpecialHandler)
    "messages_per_tick": 500,  # From server.subscriptions.SpecialHandler
    "max_retries": 10,  # From server.subscriptions.SpecialHandler
    "enable_dlq": False,  # From handler subscription_config (override)
    "blocking_timeout_ms": 5000,  # From profile
    "retry_delay_seconds": 1,  # From profile
}
```

### Example 5: Origin stream filtering

Filter events by their origin stream:

```
class UserActionNotificationHandler(
    EventHandler,
    part_of=Notification,
    stream_category="order",
    source_stream="user_actions",
    subscription_type="event_store",
):
    """Send notifications only for user-initiated order events."""

    @handle(OrderShipped)
    def notify_user(self, event):
        # Only called for OrderShipped events that originated from user_actions
        ...
```

## Configuration validation

Protean validates configuration and provides helpful error messages:

### Stream handler without an outbox

Stream subscriptions read what the outbox publishes. `init()` raises when a handler uses a stream subscription and no setting turns the [outbox](https://docs.proteanhq.com/dev/reference/configuration/#outbox) on or off:

```
ConfigurationError: These handlers use a stream subscription, and `[outbox]
enabled` is not set: `OrderEventHandler` (the handler's `subscription_type`).
The outbox writes each event, and each asynchronous command that a stream
subscription reads, to an outbox table in the caller's transaction. The outbox
processor publishes the rows to the broker that stream subscriptions read. Set
one of these values. `[outbox] enabled = false` keeps this domain running
without an outbox. With the outbox off, stream handlers run only under
synchronous processing, in the process that raises the event or submits the
command, and `init()` raises when their messages are asynchronous. `[outbox]
enabled = true` turns the outbox on. It costs outbox tables, one row per event
and per such command, one more row per external broker for a published event,
and a running outbox processor. Under `event_processing = "sync"`, a running
server then also runs each stream event handler, projector and process manager a
second time for the same event.
```

The text after each handler name says which setting selected the stream subscription. With asynchronous processing, `enabled = false` raises too, and the error names the settings that the domain can use.

A process manager with `sequential_by` reads streams in two cases:

- Its own options or the server configuration choose `stream`.
- The default broker partitions streams, whatever type the settings choose.

`init()` checks the second case after it connects the brokers. `protean check` connects no broker, so it checks only the first case.

### Outbox with no reader

`init()` raises when the outbox is on and nothing reads what it publishes:

```
ConfigurationError: `[outbox] enabled = true` turns the outbox on, and nothing
reads what it publishes: `server.default_subscription_type` is not `"stream"`,
no handler uses a stream subscription, and `[outbox] external_brokers` lists no
broker configured under `[brokers]`. The outbox writes each event, and each
asynchronous command that a stream subscription reads, to an outbox table in the
caller's transaction. The outbox processor publishes the rows to the broker that
stream subscriptions read. It costs outbox tables, one row per event and per
such command, one more row per external broker for a published event, and a
running outbox processor. Set `[outbox] enabled = false` to turn it off. With
the outbox off, stream handlers run only under synchronous processing, in the
process that raises the event or submits the command, and `init()` raises when
their messages are asynchronous. To keep it, set `subscription_type="stream"` on
a handler, set `default_subscription_type = "stream"` under `[server]`, or list
a configured broker in `external_brokers`.
```

### Asynchronous command with the outbox off

`domain.process()` raises for an asynchronous command when a stream subscription reads the command's stream category and the outbox is off. Protean does not store the command:

```
ConfigurationError: `PlaceOrder` cannot be processed asynchronously: a stream
subscription reads its stream category `shop::order:command`, and the outbox is
off, so nothing publishes the command to the broker. The command was not stored.
`OrderCommandHandler` is the first command handler registered for that category
and chose the subscription (the handler's `subscription_type`). The outbox
writes each event, and each asynchronous command that a stream subscription
reads, to an outbox table in the caller's transaction. The outbox processor
publishes the rows to the broker that stream subscriptions read. With the outbox
off, stream handlers run only under synchronous processing, in the process that
raises the event or submits the command, and `init()` raises when their messages
are asynchronous. Set `[outbox] enabled = true`, process the command with
`asynchronous=False`, or set `subscription_type = "event_store"` on
`OrderCommandHandler`. It costs outbox tables, one row per event and per such
command, one more row per external broker for a published event, and a running
outbox processor.
```

### Missing external broker

Configuring an `external_brokers` entry that doesn't match a registered broker is a startup error. This configuration is wrong on purpose: `nonexistent_broker` is not a registered broker.

```
[outbox]
external_brokers = ["nonexistent_broker"]
```

```
ValueError: External broker 'nonexistent_broker' configured in
outbox.external_brokers but not found in domain broker configuration
```

### Missing outbox table

When the outbox is on, every managed database provider needs its outbox table. The server checks for it at startup and stops when it is missing. Starting the server before running `protean db setup` gives:

```
ConfigurationError: Outbox table not found for provider 'default'. Run
'protean db setup' to create it, or 'protean db migrate' and 'protean db
upgrade' on a database under migrations.
```

### Published events without external brokers

If your domain has events with `published=True` but no `external_brokers` configured, Protean logs a warning during initialization:

```
WARNING: Domain has published events but no external_brokers configured
in outbox settings. Published events will only be dispatched internally.
```

This is informational, not an error. See [Dispatching Published Events to External Brokers](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md) to configure external dispatch.

### Invalid subscription type

```
# fragment
class OrderEventHandler(EventHandler, part_of=Order, subscription_type="invalid"):
    ...
```

An unknown subscription type does not raise. The engine logs a warning when it builds the handler's subscription and falls back to `event_store`:

```
WARNING: Unknown subscription type 'invalid', defaulting to EVENT_STORE
```

If a handler does not get the subscription you expect, check the log at startup.

### Invalid profile

```
# fragment
class OrderEventHandler(EventHandler, part_of=Order, subscription_profile="nonexistent"):
    ...
```

`init()` raises this error:

```
ConfigurationError: Unknown subscription profile 'nonexistent'.
Valid profiles: batch, debug, fast, production, projection
```

### Incompatible options

```
# fragment
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_type="event_store",
    subscription_config={"enable_dlq": True},
):
    ...
```

Protean logs no error here. `enable_dlq` controls the broker-side dead letter stream, which only a stream subscription has. So the engine turns `enable_dlq` off for an event store subscription and keeps the rest of the configuration. An event store subscription records failed positions in its own failed-position stream and retries them in a recovery pass, described in [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#eventstoresubscription).

## Configuration guidance

### 1. Use profiles as a starting point

Start with a profile and override specific options:

```
# fragment
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 50,  # Adjust based on your workload
    },
):
    ...
```

### 2. Configure at the right level

- **Handler level**: Handler-specific tuning
- **Server config**: Domain-wide defaults
- **Environment config**: Environment-specific overrides

### 3. Use `debug` profile in development

Name the `debug` profile on the handlers you are working on:

```
# domain.toml (development)
[server.subscriptions.OrderEventHandler]
profile = "debug"
```

`default_subscription_profile = "debug"` changes nothing. Protean's built-in server-level defaults set the fields that the `debug` profile changes, and the resolver applies those defaults after the profile, as the [caveat](#custom-profiles) explains.

### 4. Monitor and adjust

Start with conservative settings and adjust based on monitoring:

```
# fragment
# Start conservative
subscription_config={"messages_per_tick": 10}

# Increase after monitoring shows capacity
subscription_config={"messages_per_tick": 100}
```

### 5. Enable DLQ in production

Always enable DLQ for production workloads to capture failed messages:

```
# fragment
subscription_config={"enable_dlq": True}
```

## Related pages

- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): Subscription types
- [Running the Server](https://docs.proteanhq.com/dev/guides/server/index.md): CLI options and deployment
