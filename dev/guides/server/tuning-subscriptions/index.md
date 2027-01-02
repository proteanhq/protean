# Tuning subscriptions

How to change the way a handler consumes its stream: pick a profile, override a single setting, cap stream growth, stop a failing handler from burning through its backlog, and check how far behind it is.

For the full list of options and their defaults, see the [server configuration reference](https://docs.proteanhq.com/dev/reference/server/configuration/index.md). For why subscriptions work the way they do, see [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md).

______________________________________________________________________

## Start with a profile

A profile is a named bundle of subscription settings. Naming one is the shortest way to change how a handler consumes, and it is usually enough:

```
# domain.toml
[server.subscriptions.OrderReportProjector]
profile = "batch"
```

The `production`, `fast`, `batch` and `debug` profiles select a stream subscription, which reads what the [outbox](https://docs.proteanhq.com/dev/guides/server/outbox/#enable-the-outbox) publishes. Turn the outbox on in the same file, or `init()` raises `ConfigurationError`:

```
# domain.toml
[outbox]
enabled = true
```

Every example on this page that names one of these profiles needs that setting. In a domain with synchronous processing, [`enabled = false`](https://docs.proteanhq.com/dev/guides/server/outbox/#run-stream-handlers-without-an-outbox) is also valid.

Protean has five built-in profiles. [Profile Defaults](https://docs.proteanhq.com/dev/reference/server/configuration/#profile-defaults) lists the values each one sets.

| Profile      | Reach for it when                                                                                 |
| ------------ | ------------------------------------------------------------------------------------------------- |
| `production` | The default posture for real workloads.                                                           |
| `fast`       | Latency matters more than throughput: small batches, no idle delay.                               |
| `batch`      | Throughput matters more than latency, such as a backfill or an import.                            |
| `debug`      | You are watching one message at a time in development.                                            |
| `projection` | The handler rebuilds a read model and you want event-store replay rather than stream consumption. |

Name the profile under each handler that needs it. A built-in profile named in `default_subscription_profile` under `[server]` changes nothing, because the server-level defaults override it. See the [caveat](https://docs.proteanhq.com/dev/reference/server/configuration/#custom-profiles).

## Override one setting

You do not need a custom profile to change a single value. Handler-level keys win over the profile:

```
[server.subscriptions.NotificationHandler]
profile = "fast"
messages_per_tick = 25          # everything else stays as `fast` sets it
```

Reach for a **custom profile** only when the same combination is wanted by several handlers:

```
[server.profiles.reporting]
inherits = "batch"
messages_per_tick = 1000
max_retries = 10

[server.subscriptions.OrderReportProjector]
profile = "reporting"
```

A custom profile inherits from a built-in, not from another custom profile. The full resolution order is in the [configuration reference](https://docs.proteanhq.com/dev/reference/server/configuration/index.md).

## Stop a stream from growing forever

Stream subscriptions read from Redis streams, which keep every message until something trims them. Protean trims them, and no setting controls it. After each batch, a stream subscription asks the broker to trim the stream it read. The one exception is a category that some handler partitions with `sequential_by` on a broker that partitions streams: every handler on that category reads per-key partition streams, and Protean does not trim them. The broker removes only the entries that every consumer group on the stream has read and acknowledged, so the trim never deletes an event an existing handler still needs. A handler you add later starts at the oldest entry left. An entry that was delivered and not yet acknowledged stays until it is acknowledged, so a retry or a claim after a crash still finds it.

The stream therefore grows as large as the slowest handler lets it. To shrink an oversized stream, find the handler that is behind and fix it.

A consumer group that never reads stops all trimming on its stream, because it has not read the first entry. This happens when a consumer dies before its first read. A handler you remove and whose consumer group you leave behind stops trimming in the same way, from the last entry that group read. Delete that group to let the stream shrink again.

Trimming is approximate (Redis's `~`), so the stream can stay a little above the point every group has reached.

Only a broker that declares `STREAM_RETENTION`, such as Redis Streams, trims. On any other broker Protean does not call the trim.

Retention follows consumer progress only. There is no time-based option. For history, use the event store.

## Stop a failing handler from burning through its backlog

When a handler fails repeatedly, retrying every message as fast as the stream delivers them turns one broken dependency into a flood of dead letters. The circuit breaker pauses reads instead:

```
[server.subscriptions.PaymentHandler]
circuit_breaker_threshold = 5       # consecutive failures before it trips
circuit_breaker_reset_seconds = 30  # how long it waits before probing again
```

What you will observe when it trips:

1. **Open**: Reads stop. Messages stay in the stream and the pending list, so nothing is lost, and they are redelivered later.
1. **Half-open**: After the reset window, one probe message is allowed through.
1. **Closed** if the probe succeeds. If the probe fails, the breaker goes back to open and restarts the timer.

The breaker counts *consecutive* failures, so a single success resets the count. A subscription paused by its breaker does not make the engine unready: `/readyz` still returns 200, because the pod is healthy and the rest of its subscriptions are still working.

## Process events for the same entity in order

One subscription handles its batch one message at a time. Two events for the same order can still overlap when several workers, or several consumers in the group, read the stream. `sequential_by` partitions the stream by a key so that events sharing that key are handled one at a time, while different keys still run in parallel:

```
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    total: float


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


class OrderHandler(EventHandler, part_of=Order, sequential_by="order_id"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None: ...
```

Events for `order_id=A` are serialised against each other; events for `order_id=B` proceed independently.

- [Sequential processing reference](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md): the option, its constraints, and how partitions are discovered.
- [Designing for concurrent event processing](https://docs.proteanhq.com/dev/patterns/designing-for-concurrent-event-processing/index.md): when to reach for this instead of a process manager, and the trade-offs.
- [ADR-0028](https://docs.proteanhq.com/dev/adr/0028-partition-per-key-sequential-processing/index.md): Why partition-per-key rather than a fixed partition count, superseding the deferral recorded in [ADR-0009](https://docs.proteanhq.com/dev/adr/0009-concurrent-event-processing-strategy/index.md).

## Check how far behind a subscription is

From the command line:

```
protean subscriptions status
```

From a running engine, the readiness probe reports the same data per subscription, including circuit-breaker state:

```
curl -s localhost:8080/readyz | jq '.checks.subscriptions'
```

```
{
  "total": 12,
  "details": [
    {
      "name": "OrderProjector-order",
      "handler_name": "OrderProjector",
      "subscription_type": "stream",
      "stream_category": "order",
      "lag": 0,
      "pending": 0,
      "dlq_depth": 0,
      "status": "ok",
      "circuit_state": "closed"
    }
  ]
}
```

Both read the same source as the `protean.subscription.consumer_lag` and `protean.subscription.pending_messages` metrics, so the three never disagree. Alert on the metrics; use the probe and the CLI when you are already looking at a specific pod. The [hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md) covers the staleness fields of the `subscriptions` block in `/readyz` and the cases that block does not yet cover.

______________________________________________________________________

## Trade pickup delay for event store load

An idle event-store subscription waits longer after each empty read, up to `max_tick_interval`. That is also the longest delay before the subscription picks up a new event, unless `tick_interval` is longer. See [Idle backoff](https://docs.proteanhq.com/dev/reference/server/subscription-types/#eventstore-idle-backoff) for how the wait grows. Set the value for the whole domain:

```
# domain.toml
[server.event_store_subscription]
max_tick_interval = 0.25
```

A lower value picks up events sooner and reads the event store more often. A higher value reads less often and picks up events later. `0` turns the backoff off: the subscription waits `tick_interval` between reads, which is continuous polling when `tick_interval` is 0.

This setting applies to event-store subscriptions only. A stream subscription waits on a blocking read instead, set by `blocking_timeout_ms`.

## What to change first

If a subscription is not keeping up, work in this order:

1. **Look before tuning**: `protean subscriptions status` tells you whether the problem is lag (not reading fast enough), pending (reading but not acknowledging), or DLQ depth (failing outright). They need different fixes.
1. **Raise `messages_per_tick`** if lag is high and the handler is healthy. This is the single most effective knob, and `batch` exists to set it for you.
1. **Check the handler itself**: A slow handler is far more often the cause than a small batch size. Tuning around a handler that makes a network call per event will not save you.
1. **Only then reach for a custom profile**: If you are overriding more than two or three settings on one handler, that is the signal.

Two settings that are not performance knobs

`max_retries` and `enable_dlq` decide what happens to a message that cannot be processed. Turning retries up to hide a failing handler converts a fast, visible failure into a slow, invisible one. See [Dead letter queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md).

## Related reading

- [Server configuration reference](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Every option, its default, and the resolution order.
- [Subscription types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): Stream versus event-store consumption.
- [Hardening](https://docs.proteanhq.com/dev/guides/server/hardening/index.md): Health probes, graceful shutdown, and operational limits.
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): The metrics to alert on.
