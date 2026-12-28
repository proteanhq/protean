# `protean dlq`

The `protean dlq` command group provides tools for managing dead letter queues (DLQs). When messages fail processing after exhausting retries, the subscription moves them to DLQ streams. These commands let you list, inspect, replay, and purge those failed messages, both from the terminal and via the [Observatory dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md).

Each command reads and writes a DLQ stream on the broker that holds it. A subscriber's stream is on the broker that its `broker=` option names. Every other DLQ stream is on the `default` broker.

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
| `--limit`        | Maximum number of messages to show, at least 1 | `100`                   |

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

Permanently removes all DLQ messages for a subscription. **This cannot be undone.** When `purge` or `replay-all` acts on more than one stream, it names each stream and its broker before it asks for confirmation. It then prints a count for each stream and the total.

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

The tab and the REST API read each DLQ stream from the same broker as the CLI: the broker a subscriber names in `broker=`, and `default` for every other stream.

The DLQ tab auto-refreshes every 5 seconds alongside other dashboard panels.

## Observatory REST API

The Observatory exposes the same operations under `/api/dlq`. See [Observability](https://docs.proteanhq.com/dev/reference/server/observability/#dlq-messages-get-apidlq) for each endpoint.

## Error Handling

| Condition                                                                                                | Behavior                                                                                                                                                          |
| -------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Invalid domain path                                                                                      | Aborts with "Error loading Protean domain"                                                                                                                        |
| No default broker configured                                                                             | Aborts with "No default broker configured"                                                                                                                        |
| Some of the selected streams are on a broker without DLQ support                                         | Prints one line for each such stream, "Skipped '<stream>': broker '<name>' does not support dead letter queues", and continues with the other streams             |
| None of the selected streams is on a broker with DLQ support                                             | Aborts with "does not support dead letter queues"                                                                                                                 |
| Subscription not found                                                                                   | Aborts with "No subscription found for stream category"                                                                                                           |
| DLQ message not found (`inspect`, `replay`)                                                              | Aborts with "not found"                                                                                                                                           |
| Broker does not replay the message (`replay`), such as when another process removes the entry first      | Prints "Failed to replay message" and exits 1                                                                                                                     |
| No DLQ messages (`list`)                                                                                 | Prints "No DLQ messages found"                                                                                                                                    |
| Broker error, such as `WRONGTYPE` for a DLQ key that is not a stream, or a broker that cannot be reached | Logs `cli.command_failed` and exits with an error. `--subscription` limits a command to one stream category, so it leaves out the brokers of the other categories |

## How Messages Enter the DLQ

A stream or broker subscription moves a message to the `{stream_category}:dlq` stream after its last failed attempt, unless `enable_dlq` is off. A handler with `sequential_by` halts the partition instead and leaves the message pending. See [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#when-messages-end-up-in-the-dlq) for the rules and [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-options-reference) for the retry and DLQ options.

## Domain Discovery

The `protean dlq` commands use the same domain discovery mechanism as other CLI commands. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
