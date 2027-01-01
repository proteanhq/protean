# Dead Letter Queues

When a handler or subscriber fails to process a message, Protean retries it a configurable number of times and then moves it to a **dead letter queue (DLQ)** instead of blocking the stream. The DLQ is how you recover from handler bugs, bad data, and transient failures without losing messages or halting production.

Use the commands below to find failed messages, inspect them, replay them after a fix, and clear out messages that will never succeed. For the retry flow of each subscription type before a message reaches the DLQ, see [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#subscription-error-flows).

## Find the store that holds your failed messages

The subscription type decides where a failed message goes and which commands act on it:

| Subscription               | Where the failed message waits                                                                                    | Commands                                                                                              |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `stream` or `broker`       | The `{stream}:dlq` stream on the broker                                                                           | [`protean dlq`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)                       |
| `event_store`, the default | The event stays in the event store. The subscription records its position as `Exhausted` in its `failed-*` stream | [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) |

A subscriber always has a broker subscription. `protean subscriptions status` shows the type of every other handler. For an event-store subscription, go to [Fix and replay an event store position](#fix-and-replay-an-event-store-position).

## When messages end up in the DLQ

A message is routed to the DLQ when:

- A handler fails `max_retries` attempts in a row. The count includes the first attempt, so `max_retries = 3` runs the handler three times.
- A message cannot be deserialized. This applies to unpartitioned stream subscriptions only, and the subscription skips the retries.

The handler keeps processing the messages that follow, so one failing message does not block the stream. A partitioned stream is the exception. When the default broker is Redis Streams, a stream category with a `sequential_by` handler is split into partitions. When a message fails every attempt, the handler halts that partition and leaves the message pending for an operator. Nothing moves to the DLQ. See [Halt on poison](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering).

The examples on this page use a handler that fails when a book has no ISBN:

```
type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    isbn: str | None = field(max_length=13, default=None)


class BookAdded(Event, part_of=Book):
    book_id: BookId
    isbn: str | None = field(max_length=13, default=None)


shelf_labels: dict[str, str] = {}


def shelf_label(isbn: str) -> str:
    return isbn[-4:]


class CatalogHandler(EventHandler, part_of=Book):
    @handle(BookAdded)
    def on_book_added(self, event: BookAdded) -> None:
        shelf_labels[event.book_id] = shelf_label(event.isbn)  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]
```

______________________________________________________________________

## Discover failed messages

Start with `protean dlq list` to see what's failed across the domain:

```
$ protean dlq list --domain=library
┏━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ DLQ ID              ┃ Subscription  ┃ Consumer Group      ┃ Failure Reason ┃ Failed At           ┃ Retries ┃
┡━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ c49b4b20-9fe6-49... │ library::book │ library.CatalogHan… │ unknown        │ 2026-12-23 02:37:28 │       3 │
└─────────────────────┴───────────────┴─────────────────────┴────────────────┴─────────────────────┴─────────┘

1 DLQ message(s) found.
```

This output comes from the inline broker, with the commands and the engine in one process. That broker gives each entry a UUID. On Redis Streams the DLQ ID is the stream entry ID, such as `1708768400000-0`.

`list` cuts an ID after 16 characters. When an ID ends in `...`, get the full one from the broker in `protean shell`. For a subscriber that names another broker, use that name in place of `default`:

```
# fragment
for entry in domain.brokers["default"].dlq_list(["library::book:dlq"]):
    print(entry.dlq_id)
```

The Observatory's [`GET /api/dlq`](https://docs.proteanhq.com/dev/reference/server/observability/#dlq-messages-get-apidlq) also returns the full ID, for a stream on any broker that supports dead letter queues.

Stream and broker subscriptions write no failure reason, so the column shows `unknown`. For a stream subscription, the exception text is in the `engine.message_failed` error log and the `handler.failed` trace event. For a broker subscription, it is in the `broker.message_failed` error log. Match the entry by handler and failure time.

Filter by stream category when you know which subscription is failing:

```
$ protean dlq list --subscription=library::book --domain=library
```

______________________________________________________________________

## Inspect a failure

Pass the full DLQ ID to print the entry:

```
$ protean dlq inspect c49b4b20-9fe6-49da-86da-8c1a7fac7afc --domain=library
DLQ ID:          c49b4b20-9fe6-49da-86da-8c1a7fac7afc
Original ID:     423b2494-ecd5-4134-936e-09f71c58b79e
Stream:          library::book
Consumer Group:  library.CatalogHandler
DLQ Stream:      library::book:dlq
Failure Reason:  unknown
Failed At:       2026-12-23 02:37:28
Retry Count:     3

Payload:
{
  "data": {
    "book_id": "ae959132-56f6-481b-8c53-7c8b2635bf81",
    "isbn": null
  },
  "metadata": {
    ...
  }
}
```

The first lines come from the `_dlq_metadata` block that the subscription adds to the message. See [its fields](https://docs.proteanhq.com/dev/reference/server/subscription-types/#dead-letter-queue).

`inspect` does not print the exception. Find it in the error log or trace events described under [Discover failed messages](#discover-failed-messages), then read it beside the payload. Here the error is `TypeError: 'NoneType' object is not subscriptable`, and the payload has `"isbn": null`, so the handler needs a guard for a missing ISBN.

______________________________________________________________________

## Fix and replay

The recovery loop is always the same:

1. **Fix the handler code** that caused the failure.
1. **Deploy the fix** and restart the server.
1. **Replay** the failed message:

```
$ protean dlq replay c49b4b20-9fe6-49da-86da-8c1a7fac7afc --domain=library
Replayed message 'c49b4b20-9fe6-49da-86da-8c1a7fac7afc' to stream 'library::book'.
```

1. **Verify** the downstream effect took place (e.g., a projection row appeared, an aggregate state updated).

`replay` removes the message from the DLQ and republishes it on the original stream. The handler sees it as a new delivery, and its retries start from zero. The DLQ is then empty:

```
$ protean dlq list --domain=library
No DLQ messages found.
```

Deploy the fix first

If you replay before deploying the fix, the handler fails again and runs through its retries a second time. Protean then moves the message back to the DLQ with `retry_count` equal to `max_retries`. Deploy first, replay second.

______________________________________________________________________

## Bulk replay after a transient incident

Sometimes an external dependency (database, broker, third-party API) was down, and dozens or hundreds of messages with the same root cause have collected in the DLQ. In that case, replay the whole subscription at once:

```
$ protean dlq replay-all --subscription=library::book --domain=library
Replay all DLQ messages for subscription 'library::book'? [y/N]: y
Replayed 1 message(s) to stream 'library::book'.
```

In automation, skip the prompt with `-y`:

```
$ protean dlq replay-all --subscription=library::book --yes --domain=library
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
$ protean dlq purge --subscription=library::book --domain=library
Purge all DLQ messages for subscription 'library::book'? This cannot be undone. [y/N]: y
Purged 1 message(s) from DLQ.
```

A purged message cannot be restored. Confirm the subscription scope before typing `y`, and prefer `replay` whenever a fix is possible.

______________________________________________________________________

## Fix and replay an event store position

An event-store subscription moves past a failed event and retries it on later recovery passes. When the retries run out, it logs `Position 1 exhausted after 3 retries` and records the position as `Exhausted`.

1. **List** the exhausted positions:

   ```
   $ protean eventstore dlq list --domain=library
                      Exhausted positions: Library
   ┏━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
   ┃ Handler                ┃ Stream Category ┃ Exhausted Positions ┃
   ┡━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
   │ library.CatalogHandler │ library::book   │ 1                   │
   └────────────────────────┴─────────────────┴─────────────────────┘

   1 exhausted position(s) across 1 subscription(s).
   ```

1. **Inspect** the event at that position:

   ```
   $ protean eventstore dlq inspect 1 --domain=library
   Position:         1
   Type:             Library.BookAdded.v1
   Global Position:  1

   Data:
   {
     "book_id": "ec24e007-6885-4d4a-a382-2e55efb8116f",
     "isbn": null
   }
   ```

   Find the exception in the `engine.message_failed` error log.

1. **Fix the handler code** and deploy it.

1. **Replay** the position. The command runs the handler in its own process, so run it where the fix is installed:

   ```
   $ protean eventstore dlq replay 1 --domain=library
   Position 1 targets an event handler. Replay re-runs its handler and can apply side effects a second time.
   Replay exhausted position 1? [y/N]: y
   Replayed position 1: handler succeeded, position resolved.
   ```

   If the handler fails again, the command exits with `1` and reopens the position. The position then leaves the exhausted list, and a running server retries it after its next restart.

1. **Check** the list for positions that still wait:

   ```
   $ protean eventstore dlq list --domain=library
   No exhausted positions.
   ```

Each `replay` takes one position. When the event can never succeed, purge its position instead. The event itself stays in the event store:

```
$ protean eventstore dlq purge 1 --domain=library
Purge exhausted position 1? This appends a terminal marker; the record history is kept. [y/N]: y
Purged position 1.
```

______________________________________________________________________

## Recover from the Observatory dashboard

Every `protean dlq` operation has an equivalent in the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md)'s **DLQ tab**:

- List DLQ messages with a subscription filter.
- Click a row to inspect the full payload.
- Replay a single message or all messages for a subscription.
- Purge messages for a subscription.

The tab and the REST endpoints read each DLQ stream from the same broker as `protean dlq`. For a subscriber, that is the broker its `broker=` option names. For every other handler, it is the `default` broker.

The tab auto-refreshes every 5 seconds, so a long-running incident shows up in near-real-time without re-running `dlq list`.

For programmatic access (scripting replays from an incident runbook, for example) the same actions are exposed as REST endpoints under `/api/dlq`. See [Observability: DLQ endpoints](https://docs.proteanhq.com/dev/reference/server/observability/#dlq-messages-get-apidlq).

______________________________________________________________________

## Configure DLQ behavior

A stream or broker subscription drops a message that uses up its attempts when `enable_dlq` is `false`. It acknowledges the message and logs a warning. A partitioned stream halts instead, whatever the setting:

```
[server.stream_subscription]
enable_dlq = false

[server.broker_subscription]
enable_dlq = false
```

Without the DLQ you cannot fix and replay a message, so turn it off only when failed messages are safe to drop. [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-options-reference) lists the retry and DLQ options of each subscription type.

______________________________________________________________________

## Trim old entries and alert on depth

DLQ streams keep growing unless you trim them. Turn on the DLQ maintenance task to trim old entries and warn when a queue grows:

```
[server.dlq]
enabled = true
retention_hours = 72          # Trim entries older than 3 days
alert_threshold = 50          # Warn when a DLQ stream reaches 50 entries
```

When `enabled = true` and a DLQ-capable broker is configured (such as the inline or Redis Streams broker), the Engine runs a background task that:

1. Trims entries older than `retention_hours` from every DLQ stream, on the broker that holds it. A subscriber's DLQ stream is on the broker its `broker=` option names. Every other DLQ stream is on the `default` broker.
1. Measures each stream's depth on the same broker every `check_interval_seconds`.
1. Logs a `WARNING` and invokes `alert_callback` (if set) when depth reaches `alert_threshold`.

The task skips a DLQ stream when its broker does not support dead letter queues. When no configured broker supports them, the Engine raises `ConfigurationError` at startup.

### Route alerts to your paging system

Point `alert_callback` at a dotted import path. The callable receives the breaching stream, its current depth, and the configured threshold as keyword arguments, so its parameters must be named `dlq_stream`, `depth` and `threshold`:

```
[server.dlq]
enabled = true
alert_threshold = 50
alert_callback = "myapp.alerts.page_oncall"
```

```
# myapp/alerts.py
sent_alerts: list[dict] = []


def send_pagerduty_event(summary: str, severity: str) -> None:
    sent_alerts.append({"summary": summary, "severity": severity})


def page_oncall(dlq_stream: str, depth: int, threshold: int) -> None:
    send_pagerduty_event(
        summary=f"DLQ {dlq_stream} has {depth} entries (threshold {threshold})",
        severity="warning",
    )
```

The task calls it once per cycle while the depth stays at or above the threshold. The callback runs inside the engine, so give any network call in it a short timeout. Exceptions raised by the callback are caught and logged, and the maintenance task keeps running.

### Override per subscription

One handler can need a different retention or threshold from the rest of the domain. Name both under its `[server.subscriptions.<HandlerName>]` block:

```
[server.dlq]
enabled = true
retention_hours = 72
alert_threshold = 50

[server.subscriptions.PaymentsProjector]
dlq_retention_hours = 24      # Shorter retention for payments
dlq_alert_threshold = 5       # Warn early on payment failures
```

The overrides apply to a handler on a stream subscription. Handlers on the same stream category share one DLQ stream, so give each of them the same values.

For the full option reference, see [Configuration: DLQ Maintenance](https://docs.proteanhq.com/dev/reference/configuration/#dlq-maintenance).

______________________________________________________________________

## Common errors

| Condition                  | Behavior                                                                                                                                                                                                                                                                                                                                                                                                  |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Broker doesn't support DLQ | Every command skips a stream on such a broker and prints its name. When no selected stream is on a broker with DLQ support, the command aborts with "does not support dead letter queues". Only the inline and Redis Streams brokers implement the DLQ contract. The inline broker keeps its DLQ in memory in its own process, so a separate `protean dlq` process cannot see a running worker's entries. |
| Subscription not found     | Aborts with "No subscription found for stream category". Check the `--subscription` value against `protean subscriptions status`.                                                                                                                                                                                                                                                                         |
| DLQ message not found      | `inspect` and `replay` abort with "not found", usually because the ID was already replayed or purged. Re-run `list` to get current IDs.                                                                                                                                                                                                                                                                   |
| No DLQ messages            | `list` prints "No DLQ messages found", nothing to do.                                                                                                                                                                                                                                                                                                                                                     |

______________________________________________________________________

## See also

- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md): Retry flows, subscription-specific behavior, and version-conflict auto-retry.
- [`protean dlq`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md) and [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md): Every command option.
- [Observatory Dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md): Visual DLQ management.
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Alerting on DLQ depth and handler failures.
- [Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): Backfill streams have their own DLQ streams.
