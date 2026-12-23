# Dead Letter Queues

When a handler or subscriber fails to process a message, Protean retries it a configurable number of times and then moves it to a **dead letter queue (DLQ)** instead of blocking the stream. The DLQ is how you recover from handler bugs, bad data, and transient failures without losing messages or halting production.

Use the commands below to find failed messages, inspect them, replay them after a fix, and clear out messages that will never succeed. For the full retry flow per subscription type (how messages *enter* the DLQ) see [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md).

## When messages end up in the DLQ

A message is routed to the DLQ when:

- A handler fails `max_retries` attempts in a row. The count includes the first attempt, so `max_retries = 3` runs the handler three times.
- A message cannot be deserialized. This applies to unpartitioned stream subscriptions only, and the subscription skips the retries.

The handler keeps processing the messages that follow, so one failing message does not block the stream. A partitioned stream is the exception. When the default broker is Redis Streams, a stream category with a `sequential_by` handler is split into partitions. When a message fails every attempt, the handler halts that partition and leaves the message pending for an operator. Nothing moves to the DLQ. See [Halt on poison](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering). See [Error Handling: Subscription error flows](https://docs.proteanhq.com/dev/guides/server/error-handling/#subscription-error-flows) for the retry mechanics of each subscription type.

DLQ support depends on the broker

StreamSubscription (Redis Streams) and BrokerSubscription route failed messages to `{stream}:dlq` streams. EventStoreSubscription uses a recovery-pass model instead. Failed positions are retried from the event store rather than copied to a DLQ. When a position runs out of retries, the subscription records it as `Exhausted` in its `failed-*` stream. [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) lists, replays and purges these positions.

______________________________________________________________________

## Discover failed messages

Start with `protean dlq list` to see what's failed across the domain:

```
$ protean dlq list --domain=my_domain
┏━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ DLQ ID            ┃ Subscription ┃ Consumer Group        ┃ Failure Reason      ┃ Failed At           ┃ Retries ┃
┡━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ 1708768400000-0   │ order        │ app.OrderHandler      │ unknown             │ 2026-02-23 10:00:00 │       3 │
│ 1708768500000-0   │ payment      │ app.PaymentHandler    │ unknown             │ 2026-02-23 10:01:40 │       3 │
└───────────────────┴──────────────┴───────────────────────┴─────────────────────┴─────────────────────┴─────────┘

2 DLQ message(s) found.
```

Stream and broker subscriptions write no failure reason, so the column shows `unknown`. For a stream subscription, the exception text is in the `engine.message_failed` error log and the `handler.failed` trace event. For a broker subscription, it is in the `broker.message_failed` error log. Match the entry by handler and failure time.

Filter by stream category when you know which subscription is failing:

```
$ protean dlq list --subscription=shop::order --domain=my_domain
```

______________________________________________________________________

## Inspect a failure

Use the DLQ ID from `list` to print the entry. `inspect` prints the DLQ ID, the original message ID, the stream, the consumer group, the DLQ stream, the failure reason, the failure time, the retry count, and the payload:

```
$ protean dlq inspect 1708768400000-0 --domain=my_domain
```

Every DLQ entry carries a `_dlq_metadata` block that tells you where it came from and how many attempts ran:

```
{
  "original_stream": "order",
  "original_id": "msg-abc-123",
  "consumer_group": "app.OrderHandler",
  "consumer": "OrderHandler-host-12345-a1b2c3",
  "failed_at": "2026-02-23T10:00:00+00:00",
  "retry_count": 3
}
```

`inspect` does not print the exception. Find it in the error log or trace events described under [Discover failed messages](#discover-failed-messages), then read it beside the payload. A `KeyError: 'isbn'` on a payload with `"isbn": null` tells you the handler needs to guard against missing optional fields.

______________________________________________________________________

## Fix and replay

The recovery loop is always the same:

1. **Fix the handler code** that caused the failure.
1. **Deploy the fix** and restart the server.
1. **Replay** the failed message:

```
$ protean dlq replay 1708768400000-0 --domain=my_domain
```

1. **Verify** the downstream effect took place (e.g., a projection row appeared, an aggregate state updated).

`replay` removes the message from the DLQ and republishes it on the original stream. The handler sees it as a fresh delivery, retries start from zero.

Deploy the fix first

If you replay before deploying the fix, the handler fails again and runs through its retries a second time. Protean then moves the message back to the DLQ with `retry_count` equal to `max_retries`. Deploy first, replay second.

______________________________________________________________________

## Bulk replay after a transient incident

Sometimes an external dependency (database, broker, third-party API) was down, and dozens or hundreds of messages with the same root cause have collected in the DLQ. In that case, replay the whole subscription at once:

```
$ protean dlq replay-all --subscription=shop::order --domain=my_domain
```

You'll be prompted to confirm. In automation, skip the prompt with `-y`:

```
$ protean dlq replay-all --subscription=shop::order --yes --domain=my_domain
```

Only replay in bulk when you're confident the root cause is resolved. If the underlying handler bug still exists, every replayed message will fail again and end up back in the DLQ, multiplying rather than reducing the incident.

______________________________________________________________________

## Purge messages that will never succeed

Some DLQ entries are truly unrecoverable:

- The payload was produced by a deleted feature.
- The event refers to an aggregate that no longer exists.
- The bad data has been superseded by a later event.

In those cases, purge them rather than replay:

```
$ protean dlq purge --subscription=shop::order --domain=my_domain
```

This is **irreversible**, there's no "undo" once a DLQ message is purged. Confirm the subscription scope before typing `y`, and prefer `replay` whenever a fix is possible.

______________________________________________________________________

## Recover from the Observatory dashboard

Every CLI operation has an equivalent in the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md)'s **DLQ tab**:

- List DLQ messages with a subscription filter.
- Click a row to inspect the full payload.
- Replay a single message or all messages for a subscription.
- Purge messages for a subscription.

The tab auto-refreshes every 5 seconds, so a long-running incident shows up in near-real-time without re-running `dlq list`.

For programmatic access (scripting replays from an incident runbook, for example) the same actions are exposed as REST endpoints under `/api/dlq`. See [Observability: DLQ endpoints](https://docs.proteanhq.com/dev/reference/server/observability/#dlq-messages-get-apidlq).

______________________________________________________________________

## Configure DLQ behavior

DLQ behavior is configured per subscription type in `domain.toml`:

```
[server.stream_subscription]
max_retries = 3              # Attempts in total, the first included
retry_delay_seconds = 1      # Wait before requesting redelivery
enable_dlq = true            # Set false to discard messages instead

[server.broker_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

Set `enable_dlq = false` only if you're certain failed messages are safe to drop. Without the DLQ you lose the fix-and-replay workflow entirely. The full configuration matrix is in [Error Handling: Configuration reference](https://docs.proteanhq.com/dev/guides/server/error-handling/#configuration-reference).

______________________________________________________________________

## Trim old entries and alert on depth

DLQ streams grow unboundedly unless you trim them. Turn on the DLQ maintenance task to automate retention and depth alerts:

```
[server.dlq]
enabled = true                # Off by default — opt in explicitly
retention_hours = 168         # Trim entries older than 7 days
alert_threshold = 100         # Warn when a DLQ stream reaches 100 entries
check_interval_seconds = 60   # Maintenance cycle cadence
```

When `enabled = true` and a DLQ-capable broker is configured (the inline or Redis Streams broker), the Engine runs a background task that:

1. Trims entries older than `retention_hours` from every DLQ stream, on the broker that holds it. A subscriber's DLQ stream is on the broker its `broker=` option names. Every other DLQ stream is on the `default` broker.
1. Measures each stream's depth on the same broker every `check_interval_seconds`.
1. Logs a `WARNING` and invokes `alert_callback` (if set) when depth reaches `alert_threshold`.

The task skips a DLQ stream when its broker does not support dead letter queues.

### Route alerts to your paging system

Point `alert_callback` at a dotted import path. The callable receives the breaching stream, its current depth, and the configured threshold:

```
[server.dlq]
enabled = true
alert_threshold = 50
alert_callback = "myapp.alerts.page_oncall"
```

```
# myapp/alerts.py
def page_oncall(dlq_stream: str, depth: int, threshold: int) -> None:
    send_pagerduty_event(
        summary=f"DLQ {dlq_stream} has {depth} entries (threshold {threshold})",
        severity="warning",
    )
```

Exceptions raised by the callback are caught and logged. They never crash the maintenance task. Use `alert_callback` to send alerts to PagerDuty, Slack, OpsGenie, or another on-call system.

### Override per subscription

Some DLQ streams are tolerant (large, slow-moving backfill); others are critical (tiny, should stay empty). Override the global defaults for a specific handler:

```
[server.dlq]
enabled = true
retention_hours = 168
alert_threshold = 100

[server.subscriptions.PaymentsProjector]
dlq_retention_hours = 24      # Shorter — faster cleanup for payments
dlq_alert_threshold = 5       # Tighter — page early on payment failures
```

Handlers on the same stream category share one DLQ stream, so give each of them the same values.

For the full option reference, see [Configuration: DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance).

______________________________________________________________________

## Common errors

| Condition                  | Behavior                                                                                                                                                                                                                                                                                          |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Broker doesn't support DLQ | `inspect`, `replay`, and `purge` abort with "does not support dead letter queues". Only the inline and Redis Streams brokers implement the DLQ contract. The inline broker keeps its DLQ in memory in its own process, so a separate `protean dlq` process cannot see a running worker's entries. |
| Subscription not found     | Aborts with "No subscription found for stream category". Check the `--subscription` value against `protean subscriptions status`.                                                                                                                                                                 |
| DLQ message not found      | `inspect` and `replay` abort with "not found", usually because the ID was already replayed or purged. Re-run `list` to get current IDs.                                                                                                                                                           |
| No DLQ messages            | `list` prints "No DLQ messages found", nothing to do.                                                                                                                                                                                                                                             |

______________________________________________________________________

## See also

- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md): Retry flows, subscription-specific behavior, and version-conflict auto-retry.
- [`protean dlq` CLI Reference](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md): Full command options, output formats, and REST API.
- [Observatory Dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md): Visual DLQ management.
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Alerting on DLQ depth and handler failures.
- [Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): Backfill streams use separate `{stream}:backfill:dlq` queues.
