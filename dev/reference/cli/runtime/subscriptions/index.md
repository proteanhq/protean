# protean subscriptions

Monitor subscription lag and health for all handlers in a Protean domain.

## Commands

### `protean subscriptions status`

Display a table showing each subscription's lag in messages, lag in seconds, pending count, DLQ depth, consumer count, and overall health status.

```
protean subscriptions status --domain=my_app
```

```
                                     Subscriptions: my_app
┏━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┓
┃ Handler         ┃ Type        ┃ Stream  ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━━┩
│ OrderProjector  │ event_store │ order   │   0 │     0.0 │       0 │   - │         - │ ok      │
│ SlowProjector   │ event_store │ order   │  12 │     8.4 │       0 │   - │         - │ lagging │
│ PaymentHandler  │ stream      │ payment │  42 │       - │       3 │   1 │         2 │ lagging │
│ OutboxProcessor │ outbox      │ db→brk  │   5 │       - │       5 │   - │         - │ lagging │
└─────────────────┴─────────────┴─────────┴─────┴─────────┴─────────┴─────┴───────────┴─────────┘

4 subscription(s), 1 ok, 3 lagging, total lag: 59
```

`Lag (s)` is how far behind the subscription is in wall-clock seconds: `0.0` when caught up, the time since the last processed position when lagging. Only event-store subscriptions track it today, so every other type shows `-`. A `-` means the seconds are unavailable, which is not the same as `0.0` (caught up).

`Consumers` is the number of consumers in the handler's consumer group. Redis can keep a consumer from an earlier server run, so the count can grow when the server restarts.

### Options

| Option     | Description                        | Default                 |
| ---------- | ---------------------------------- | ----------------------- |
| `--domain` | Domain module path                 | `.` (current directory) |
| `--json`   | Output raw JSON instead of a table | `False`                 |

### JSON output

Use `--json` for machine-readable output suitable for scripting or integration with external monitoring:

```
protean subscriptions status --domain=my_app --json
```

The output is the shared [result envelope](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md), with the per-subscription list under `data.subscriptions`:

```
{
  "version": "0.1.0",
  "status": "pass",
  "data": {
    "subscriptions": [
      {
        "name": "order-projector",
        "handler_name": "OrderProjector",
        "subscription_type": "event_store",
        "stream_category": "order",
        "lag": 0,
        "lag_seconds": 0.0,
        "pending": 0,
        "current_position": "42",
        "head_position": "42",
        "position_stream": "position-OrderProjector-order",
        "recovery_checkpoint_stream": "recovery-checkpoint-OrderProjector-order",
        "failed_positions_stream": "failed-OrderProjector-order",
        "status": "ok",
        "consumer_count": 0,
        "dlq_depth": 0
      }
    ]
  },
  "diagnostics": []
}
```

stdout carries exactly this one object; logs go to stderr, so a `| jq` pipe stays parseable.

For an event-store subscription, `position_stream` names the checkpoint stream (`position-{subscriber_name}-{category}`). Protean reads the subscription's position from this stream, and [`protean recover --reset-beyond-head`](https://docs.proteanhq.com/dev/reference/cli/runtime/recover/index.md) writes to it. The `recovery_checkpoint_stream` (`recovery-checkpoint-{subscriber_name}-{category}`) and `failed_positions_stream` (`failed-{subscriber_name}-{category}`) are the recovery-pass streams the same command scans and clears. All three are `null` for broker, stream, and outbox subscriptions, which do not track event-store recovery state.

## Subscription types

The command discovers all subscriptions from the domain registry and queries the appropriate backend for each:

| Type          | Backend                      | Lag calculation                                                         |
| ------------- | ---------------------------- | ----------------------------------------------------------------------- |
| `event_store` | Event store position streams | `head_position - current_position`                                      |
| `stream`      | Redis consumer groups        | Native lag (Redis 7.0+), or an `xrange` count when Redis reports no lag |
| `broker`      | Broker consumer group info   | Same as stream for Redis brokers                                        |
| `outbox`      | Outbox repository            | `pending + processing` count                                            |

## Status values

| Status    | Meaning                                 |
| --------- | --------------------------------------- |
| `ok`      | Caught up, lag is 0 and nothing pending |
| `lagging` | Behind, lag > 0 or pending > 0          |
| `unknown` | Unable to query backend infrastructure  |

## How it works

This command does **not** require the engine to be running. It walks the domain registry to discover what subscriptions would exist, then queries infrastructure directly:

1. Event handlers, command handlers, projectors, process managers, and subscribers are discovered from `domain.registry`
1. The `ConfigResolver` determines each handler's subscription type
1. For event store subscriptions, position streams and `category_head_position()` are queried. `dlq_depth` counts the positions whose latest record in the subscription's `failed-*` stream is `Exhausted`
1. For stream subscriptions, Redis `XINFO GROUPS` and `XLEN` are queried. `dlq_depth` counts the entries in `{stream}:dlq`, and in `{stream}:{backfill_suffix}:dlq` when priority lanes are on. When the `default` broker is not Redis, the status is `unknown` and `dlq_depth` still counts these entries. It also counts them for a `sequential_by` category with no partition left
1. For broker subscriptions, the subscriber's own broker is queried. `dlq_depth` counts the entries in `{stream}:dlq` on that broker, and is `0` when the broker has no dead letter queue support. For both types, a DLQ stream that cannot be read counts as `0`
1. For outbox processors, `count_by_status()` is queried

## See also

- [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Observatory dashboard and REST API (includes `/api/subscriptions` endpoint)
- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): How StreamSubscription and EventStoreSubscription work
- [Run the Server](https://docs.proteanhq.com/dev/guides/server/index.md): Starting and monitoring the engine
