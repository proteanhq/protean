# `protean dlq`

The `protean dlq` command group provides tools for managing dead letter queues (DLQs). When messages fail processing after exhausting retries, the subscription moves them to DLQ streams. These commands let you list, inspect, replay, and purge those failed messages, both from the terminal and via the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md).

All commands accept a `--domain` option to specify the domain module path (defaults to the current directory).

## Commands

| Command                  | Description                                         |
| ------------------------ | --------------------------------------------------- |
| `protean dlq list`       | List failed messages across DLQ streams             |
| `protean dlq inspect`    | Show full details of a DLQ message                  |
| `protean dlq replay`     | Replay a single message back to its original stream |
| `protean dlq replay-all` | Replay all DLQ messages for a subscription          |
| `protean dlq purge`      | Purge all DLQ messages for a subscription           |

## `protean dlq list`

Lists failed messages across all DLQ streams, or filtered by subscription.

```
# List all DLQ messages
protean dlq list --domain=my_domain

# Filter by subscription (stream category)
protean dlq list --subscription=shop::order --domain=my_domain

# Limit results
protean dlq list --limit=50 --domain=my_domain
```

**Options**

| Option           | Description                                    | Default                 |
| ---------------- | ---------------------------------------------- | ----------------------- |
| `--domain`       | Domain module path                             | `.` (current directory) |
| `--subscription` | Filter by stream category (e.g. `shop::order`) | All subscriptions       |
| `--limit`        | Maximum number of messages to show             | `100`                   |

**Output**

```
┏━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ DLQ ID             ┃ Subscription ┃ Consumer Group          ┃ Failure Reason        ┃ Failed At           ┃ Retries ┃
┡━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ 1708768400000-0    │ order        │ app.handlers.OrderHa... │ unknown               │ 2026-02-23 10:00:00 │       3 │
│ 1708768500000-0    │ payment      │ app.handlers.Payment... │ unknown               │ 2026-02-23 10:01:40 │       3 │
└────────────────────┴──────────────┴─────────────────────────┴───────────────────────┴─────────────────────┴─────────┘

2 DLQ message(s) found.
```

Stream and broker subscriptions write no failure reason, so the column shows `unknown`. For a stream subscription, the exception text is in the `engine.message_failed` error log and the `handler.failed` trace event. For a broker subscription, it is in the `broker.message_failed` error log. Match the entry by handler and failure time.

## `protean dlq inspect`

Displays the full details of a specific DLQ message, including its complete payload.

```
protean dlq inspect "1708768400000-0" --domain=my_domain
```

**Options**

| Option           | Description                                | Default                 |
| ---------------- | ------------------------------------------ | ----------------------- |
| `DLQ_ID`         | DLQ entry identifier (positional argument) | Required                |
| `--domain`       | Domain module path                         | `.` (current directory) |
| `--subscription` | Stream category to search in               | All subscriptions       |

## `protean dlq replay`

Replays a single DLQ message back to its original stream for reprocessing. The message is removed from the DLQ and published as a new message there.

```
protean dlq replay "1708768400000-0" --domain=my_domain
```

**Options**

| Option           | Description                                | Default                 |
| ---------------- | ------------------------------------------ | ----------------------- |
| `DLQ_ID`         | DLQ entry identifier (positional argument) | Required                |
| `--domain`       | Domain module path                         | `.` (current directory) |
| `--subscription` | Stream category to search in               | All subscriptions       |

## `protean dlq replay-all`

Replays all DLQ messages for a given subscription back to the original stream. This is a bulk operation, use with caution.

```
# Interactive (prompts for confirmation)
protean dlq replay-all --subscription=shop::order --domain=my_domain

# Skip confirmation
protean dlq replay-all --subscription=shop::order --yes --domain=my_domain
```

**Options**

| Option           | Description                | Default                 |
| ---------------- | -------------------------- | ----------------------- |
| `--subscription` | Stream category (required) | Required                |
| `--domain`       | Domain module path         | `.` (current directory) |
| `--yes` / `-y`   | Skip confirmation prompt   | `False`                 |

## `protean dlq purge`

Permanently removes all DLQ messages for a subscription. **This cannot be undone.**

```
# Interactive (prompts for confirmation)
protean dlq purge --subscription=shop::order --domain=my_domain

# Skip confirmation
protean dlq purge --subscription=shop::order --yes --domain=my_domain
```

**Options**

| Option           | Description                | Default                 |
| ---------------- | -------------------------- | ----------------------- |
| `--subscription` | Stream category (required) | Required                |
| `--domain`       | Domain module path         | `.` (current directory) |
| `--yes` / `-y`   | Skip confirmation prompt   | `False`                 |

## Observatory Dashboard

In addition to the CLI, the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md) provides a **DLQ tab** for visual management:

- **List**: View all DLQ messages with subscription filter
- **Inspect**: Click any message to view its full payload
- **Replay**: Replay individual messages or all messages for a subscription
- **Purge**: Clear all DLQ messages for a subscription

The DLQ tab auto-refreshes every 5 seconds alongside other dashboard panels.

## Observatory REST API

The Observatory exposes DLQ management endpoints for programmatic access:

| Endpoint                   | Method | Description                                       |
| -------------------------- | ------ | ------------------------------------------------- |
| `/api/dlq`                 | GET    | List DLQ messages (`?subscription=...&limit=...`) |
| `/api/dlq/{dlq_id}`        | GET    | Inspect a single DLQ message                      |
| `/api/dlq/{dlq_id}/replay` | POST   | Replay a single message                           |
| `/api/dlq/replay-all`      | POST   | Replay all messages (`?subscription=...`)         |
| `/api/dlq`                 | DELETE | Purge all messages (`?subscription=...`)          |

## Error Handling

| Condition                                                            | Behavior                                                |
| -------------------------------------------------------------------- | ------------------------------------------------------- |
| Invalid domain path                                                  | Aborts with "Error loading Protean domain"              |
| No default broker configured                                         | Aborts with "No default broker configured"              |
| Broker doesn't support DLQ                                           | Aborts with "does not support dead letter queues"       |
| Subscription not found                                               | Aborts with "No subscription found for stream category" |
| DLQ message not found (`inspect`, `replay`)                          | Aborts with "not found"                                 |
| No DLQ messages (`list`)                                             | Prints "No DLQ messages found"                          |
| Broker error, such as `WRONGTYPE` for a DLQ key that is not a stream | Logs `cli.command_failed` and exits with an error       |

## How Messages Enter the DLQ

Messages are moved to the DLQ when they fail processing after exhausting all retry attempts. Both **StreamSubscription** and **BrokerSubscription** track retry counts per message and route failed messages to `{stream_category}:dlq` streams after `max_retries` failed attempts. The count includes the first attempt. A partitioned stream halts the partition instead and leaves the message pending. See [Halt on poison](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering).

DLQ behavior is configured per subscription type in `domain.toml`:

```
[server.stream_subscription]
max_retries = 3        # Attempts in total, the first included
enable_dlq = true      # Set false to discard instead

[server.broker_subscription]
max_retries = 3
enable_dlq = true
```

For the full error handling guide, see [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md). For subscription lifecycle details, see [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md).

## Domain Discovery

The `protean dlq` commands use the same domain discovery mechanism as other CLI commands. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
