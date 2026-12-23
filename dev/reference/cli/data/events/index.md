# `protean events`

The `protean events` command group provides tools for inspecting the event store. These commands help you read events from streams, view statistics across aggregates, search for specific event types, and display the full event history of an aggregate instance, all without writing custom scripts.

All commands accept a `--domain` option to specify the domain module path (defaults to the current directory).

## Commands

| Command                  | Description                                                          |
| ------------------------ | -------------------------------------------------------------------- |
| `protean events read`    | Read and display events from a stream                                |
| `protean events stats`   | Show stream statistics across the domain                             |
| `protean events search`  | Search for events by type across streams                             |
| `protean events history` | Display the event timeline for an aggregate instance                 |
| `protean events trace`   | Follow the full causal chain for a correlation ID                    |
| `protean events catalog` | List every event with version, deprecation, upcasters, and consumers |

Most commands read the **event store** and need a live `--domain`. `catalog` is the exception: it reads the **domain contract** (the IR), so it also accepts a serialized `--ir` file.

## `protean events read`

Reads events from a specific stream (entity stream or category stream) and displays them in a formatted table.

```
# Read from an entity stream
protean events read "test::user-abc123" --domain=my_domain

# Read from a category stream (all events for an aggregate type)
protean events read "test::user" --domain=my_domain

# Read from a specific position with a limit
protean events read "test::user-abc123" --from 5 --limit 10 --domain=my_domain

# Include full event data payloads
protean events read "test::user-abc123" --data --domain=my_domain

# Include correlation and causation IDs
protean events read "test::user-abc123" --trace --domain=my_domain
```

**Options**

| Option               | Description                               | Default                 |
| -------------------- | ----------------------------------------- | ----------------------- |
| `STREAM`             | Stream name (positional argument)         | Required                |
| `--domain`           | Domain module path                        | `.` (current directory) |
| `--from`             | Start reading from this position          | `0`                     |
| `--limit`            | Maximum number of events to display       | `20`                    |
| `--data/--no-data`   | Show full event data payloads             | `--no-data`             |
| `--trace/--no-trace` | Show correlation and causation ID columns | `--no-trace`            |

**Output**

```
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                    ┃ Time                ┃ Data Keys   ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━┩
│        0 │          1 │ App.UserRegistered.v1   │ 2026-02-22 10:30:00 │ name, email │
│        1 │          5 │ App.UserEmailChanged.v1 │ 2026-02-22 10:31:00 │ email       │
└──────────┴────────────┴─────────────────────────┴─────────────────────┴─────────────┘

Showing 2 event(s) from position 0
```

## `protean events stats`

Displays aggregate-level statistics: instance counts, event counts, and the most recent event per aggregate.

```
protean events stats --domain=my_domain
```

**Options**

| Option     | Description        | Default                 |
| ---------- | ------------------ | ----------------------- |
| `--domain` | Domain module path | `.` (current directory) |

**Output**

```
┏━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Aggregate ┃ Stream Category ┃ ES? ┃ Instances ┃ Events ┃ Latest Type           ┃ Latest Time         ┃
┡━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ User      │ app::user       │ Yes │        15 │     47 │ App.UserUpdated.v1    │ 2026-02-22 10:30:00 │
│ Order     │ app::order      │ No  │         8 │     23 │ App.OrderPlaced.v1    │ 2026-02-22 09:15:00 │
└───────────┴─────────────────┴─────┴───────────┴────────┴───────────────────────┴─────────────────────┘

Total: 70 event(s) across 23 aggregate instance(s)
```

The **ES?** column indicates whether the aggregate is configured as event-sourced (`event_sourced=True`).

## `protean events search`

Searches for events matching a type name. Supports both exact and partial matching.

```
# Partial match (case-insensitive substring match)
protean events search --type=UserRegistered --domain=my_domain

# Exact match (when type contains dots)
protean events search --type=App.UserRegistered.v1 --domain=my_domain

# Restrict to a specific stream category
protean events search --type=UserRegistered --category=app::user --domain=my_domain

# Limit results and show data
protean events search --type=UserRegistered --limit=5 --data --domain=my_domain

# Include trace IDs
protean events search --type=UserRegistered --trace --domain=my_domain
```

**Options**

| Option               | Description                               | Default                 |
| -------------------- | ----------------------------------------- | ----------------------- |
| `--type`             | Event type to search for                  | Required                |
| `--domain`           | Domain module path                        | `.` (current directory) |
| `--category`         | Restrict search to a stream category      | All streams (`$all`)    |
| `--limit`            | Maximum number of results to display      | `20`                    |
| `--data/--no-data`   | Show full event data payloads             | `--no-data`             |
| `--trace/--no-trace` | Show correlation and causation ID columns | `--no-trace`            |

**Type matching rules:**

- If the search term contains dots (e.g., `App.UserRegistered.v1`), an **exact match** is performed against the event type.
- Otherwise, a **case-insensitive substring match** is used, so `User` matches `App.UserRegistered.v1`, `App.UserUpdated.v1`, etc.

## `protean events history`

Displays the full event timeline for a specific aggregate instance, including snapshot information when available.

```
# Show event timeline
protean events history --aggregate=User --id=abc-123 --domain=my_domain

# Include full event data
protean events history --aggregate=User --id=abc-123 --data --domain=my_domain

# Include trace IDs
protean events history --aggregate=User --id=abc-123 --trace --domain=my_domain
```

**Options**

| Option               | Description                               | Default                 |
| -------------------- | ----------------------------------------- | ----------------------- |
| `--aggregate`        | Aggregate class name (e.g. `User`)        | Required                |
| `--id`               | Aggregate instance identifier             | Required                |
| `--domain`           | Domain module path                        | `.` (current directory) |
| `--data/--no-data`   | Show full event data payloads             | `--no-data`             |
| `--trace/--no-trace` | Show correlation and causation ID columns | `--no-trace`            |

**Output**

```
         User (abc-123)
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┓
┃ Version ┃ Type                    ┃ Time                ┃ Data Keys   ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━┩
│       0 │ App.UserRegistered.v1   │ 2026-02-22 10:30:00 │ name, email │
│       1 │ App.UserEmailChanged.v1 │ 2026-02-22 10:31:00 │ email       │
│       2 │ App.UserDeactivated.v1  │ 2026-02-22 10:32:00 │ reason      │
└─────────┴─────────────────────────┴─────────────────────┴─────────────┘
Snapshot exists at version 1

User (abc-123): 3 event(s), current version: 2
```

## `protean events trace`

Follows the full causal chain for a given `correlation_id`. Scans all messages in the event store that share the same correlation ID and displays them as a **causation tree** (default) or a **flat table**.

```
# Tree view (default) — shows parent-child causation structure
protean events trace "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6" --domain=my_domain

# Flat table view — chronological list with trace columns
protean events trace "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6" --flat --domain=my_domain

# Include full event data payloads (works with both views)
protean events trace "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6" --data --domain=my_domain
```

**Options**

| Option             | Description                                   | Default                 |
| ------------------ | --------------------------------------------- | ----------------------- |
| `CORRELATION_ID`   | Correlation ID to trace (positional argument) | Required                |
| `--domain`         | Domain module path                            | `.` (current directory) |
| `--data/--no-data` | Show full event data payloads                 | `--no-data`             |
| `--flat/--tree`    | Show flat table instead of causation tree     | `--tree`                |

**Tree output** (default)

The tree view uses `build_causation_tree()` to reconstruct the parent-child relationships between commands and events. Each node shows a `CMD` or `EVT` badge, the message type, the message ID, and a timestamp. The tree cuts a message ID longer than 40 characters:

```
CMD App.PlaceOrder.v1 (7c2f9e4a-1b3d-4e5f-8a6b-9c0d1e2f3a4b) @ 2026-02-22 10:30:00
├── EVT App.OrderPlaced.v1 (app::order-abc123-0) @ 2026-02-22 10:30:00
│   └── CMD App.ReserveInventory.v1 (3e8d1c6b-5a4f-4b2e-9d7c-0f1a2b3c4d5e) @ 2026-02-22 10:30:01
│       └── EVT App.InventoryReserved.v1 (app::inventory-inv456-0) @ 2026-02-22 10:30:02
└── EVT App.OrderConfirmed.v1 (app::order-abc123-1) @ 2026-02-22 10:30:01

Causation tree: 5 message(s) for correlation ID 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6'
```

**Flat output** (`--flat`)

The flat view shows all matching messages in a chronological table with stream, type, time, correlation ID, causation ID and data keys columns:

```
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                     ┃ Stream                        ┃ Time                ┃ Correlation ID ┃ Causation ID                         ┃ Data Keys              ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          1 │ App.PlaceOrder.v1        │ app::order:command-abc123     │ 2026-02-22 10:30:00 │ a1b2c3d4...    │                                      │ order_id, customer     │
│        0 │          2 │ App.OrderPlaced.v1       │ app::order-abc123             │ 2026-02-22 10:30:00 │ a1b2c3d4...    │ 7c2f9e4a-1b3d-4e5f-8a6b-9c0d1e2f3a4b │ order_id, customer     │
│        0 │          3 │ App.ReserveInventory.v1  │ app::inventory:command-inv456 │ 2026-02-22 10:30:01 │ a1b2c3d4...    │ app::order-abc123-0                  │ inventory_id, order_id │
│        1 │          4 │ App.OrderConfirmed.v1    │ app::order-abc123             │ 2026-02-22 10:30:01 │ a1b2c3d4...    │ 7c2f9e4a-1b3d-4e5f-8a6b-9c0d1e2f3a4b │ order_id               │
│        0 │          5 │ App.InventoryReserved.v1 │ app::inventory-inv456         │ 2026-02-22 10:30:02 │ a1b2c3d4...    │ 3e8d1c6b-5a4f-4b2e-9d7c-0f1a2b3c4d5e │ inventory_id, order_id │
└──────────┴────────────┴──────────────────────────┴───────────────────────────────┴─────────────────────┴────────────────┴──────────────────────────────────────┴────────────────────────┘

Found 5 event(s) for correlation ID 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6'
```

The tree view is most useful for debugging because it shows causal relationships in one view. The flat view is useful when you need to see exact positions and timestamps for every message.

See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for details on how correlation and causation IDs work, including the programmatic causation chain API.

## `protean events catalog`

Lists every concrete event in the domain with its **evolution status**: version, deprecation and supersession markers, upcaster chain, and the consumers (event handlers, projectors, and process managers) that subscribe to it. Unlike the other `events` commands, `catalog` reads the domain **IR** (the contract) instead of the event store, so it does not need a running event store. You can point it at a live domain (`--domain`) **or** a serialized IR file (`--ir`).

The catalog covers events that belong to an aggregate cluster (every event you raise). Abstract events and events on internal aggregates are not listed, and broker **subscribers** are not counted among an event's consumers.

```
# From a live domain
protean events catalog --domain=my_domain

# From a serialized IR file
protean events catalog --ir=.protean/ir.json

# Machine-readable output
protean events catalog --domain=my_domain --json
```

**Options**

| Option           | Description                                   | Default |
| ---------------- | --------------------------------------------- | ------- |
| `--domain`, `-d` | Domain module path                            |         |
| `--ir`           | Path to an IR JSON file                       |         |
| `--json`         | Output the catalog as JSON instead of a table | `false` |

Exactly one of `--domain` or `--ir` is required; they are mutually exclusive.

**Output**

```
                                  Event Catalog
┏━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━┓
┃ Event        ┃ Type                  ┃ Ver ┃ Deprecated       ┃ Superseded By ┃ Upcasters ┃ Consumers         ┃
┡━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━┩
│ OrderCreated │ Shop.OrderCreated.v1  │   1 │ since 0.15,      │ OrderPlaced   │ -         │ -                 │
│              │                       │     │ removal 0.18     │               │           │                   │
│ OrderPlaced  │ Shop.OrderPlaced.v3   │   3 │ -                │ -             │ v1→v2→v3  │ OrderNotifications │
└──────────────┴───────────────────────┴─────┴──────────────────┴───────────────┴───────────┴───────────────────┘

2 event(s)
```

With `--json`, the output is the shared [result envelope](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md), with the event list under `data.events`. Each entry additionally includes the event's `fqn`, owning `aggregate`, `published`/`is_fact_event` flags, and full `fields`, so the output is a complete contract dump suitable for tooling:

```
{
  "version": "0.1.0",
  "status": "pass",
  "data": {
    "events": [
      { "name": "OrderPlaced", "type": "Shop.OrderPlaced.v3", "version": 3, "...": "..." }
    ]
  },
  "diagnostics": []
}
```

Under `--json`, the command reports any usage or load error (neither `--domain` nor `--ir`, both at once, an unloadable domain, or a missing/unreadable/non-object `--ir` file) as the error envelope (`status="error"`, the message under `data.error`) on stdout and exits `2`. Stdout then holds exactly one object, so a `| jq` pipe can still parse it.

Without `--json`, both error kinds print to stderr and leave stdout empty. A usage error (neither `--domain` nor `--ir`, or both) exits `2`. A load error (unloadable domain, unreadable `--ir` file) exits `1`.

Together with `protean schema generate --format all` (which emits the matching versioned `.protean/schemas/` tree in JSON, Avro, and Protobuf) the catalog forms a **local schema-registry on-ramp**: exactly what an external registry (Confluent, Apicurio) would publish, without integrating the service. See [`protean schema`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md).

## Error Handling

| Condition                                   | Behavior                                                                                                    |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Invalid domain path                         | Aborts with "Error loading Protean domain" (under `catalog --json`, the error envelope on stdout, exit `2`) |
| Aggregate not found in registry (`history`) | Aborts with "not found in domain"                                                                           |
| No events in stream (`read`)                | Prints "No events found in stream"                                                                          |
| No matching events (`search`)               | Prints "No events found matching type"                                                                      |
| No events for aggregate (`history`)         | Prints "No events found for \<Aggregate>"                                                                   |
| No aggregates in domain (`stats`)           | Prints "No aggregates registered"                                                                           |
| No events for correlation ID (`trace`)      | Prints "No events found for correlation ID"                                                                 |

## Domain Discovery

The `protean events` commands use the same domain discovery mechanism as other CLI commands. The `--domain` option accepts:

- A Python module path: `my_package.domain`
- A file path: `src/my_domain.py`
- A module with instance name: `my_domain:custom_domain`
- `.` (default): Searches the current directory

See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
