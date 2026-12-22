# Chapter 19: The Great Catalog Import, Run on Priority Lanes

Bookshelf has acquired the catalog of **Vintage Press**, 50,000 books that need
to be imported. Running 50,000 `AddBook` commands through the normal pipeline would
flood the Redis streams and starve real-time orders and browsing. We need a way
to run the import without delaying production traffic.

## Priority Lanes

Protean supports **priority lanes**, two Redis streams for each stream
category:

| Lane | Purpose | Priority Levels |
|------|---------|-----------------|
| **Primary** | Normal production traffic | NORMAL, HIGH, CRITICAL |
| **Backfill** | Bulk operations, migrations | BULK, LOW |

The outbox processor publishes each event to the lane that its priority
selects. On each turn, a stream subscription reads the primary lane first. It
reads the backfill lane only when that read finds the primary lane empty, and
then it reads both lanes together. The priority holds per batch: a production
event that arrives while a backfill batch runs waits for that batch to finish.

Lanes apply only to messages that a stream subscription reads, so they need
`default_subscription_type = "stream"`, as configured in Chapter 12.

## Configuration

Enable priority lanes in `domain.toml`. Add the table after `[server]`:

```toml
[server.priority_lanes]
enabled = true
```

## The Import Script

Vintage Press sends the catalog as a CSV file with a header row. This sample,
`vintage_press.csv`, has three of the 50,000 rows:

```text
title,author,isbn,price
Homage to Catalonia,George Orwell,9780141183053,22.50
Down and Out in Paris and London,George Orwell,,11.00
The Road to Wigan Pier,George Orwell,9780141185293,12.99
```

Create `import_vintage_press.py` in the project root, next to `domain.toml`:

```python
--8<-- "guides/getting-started/tutorial/ch19/import_vintage_press.py:full"
```

The `processing_priority(Priority.BULK)` context manager gives every command
processed inside it, and every event those commands raise, the `BULK`
priority. The outbox processor publishes these events to the backfill lane
in place of the primary lane.

You can also set priority on one `domain.process()` call:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch19/domain.py:per_command"
```

## Running the Import

Start the import in one terminal while the server processes both lanes:

```shell
# Terminal 1: server (processes both lanes)
$ protean server --domain bookshelf

# Terminal 2: run the bulk import
$ python import_vintage_press.py vintage_press.csv
Import complete: 3 books imported with BULK priority.

# Terminal 3: production traffic continues normally
$ curl -X POST http://localhost:8000/orders ...
```

The script prints a progress line after every 10,000 books, so the full
catalog prints `Progress: 10,000 books imported...` through
`Progress: 50,000 books imported...` before the last line.

## Monitoring the Import

Check the subscriptions while the import runs. This status comes from an
import of 3,000 books:

```shell
$ protean subscriptions status --domain bookshelf
                                             Subscriptions: bookshelf
┏━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┓
┃ Handler              ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━━┩
│ BookEventHandler     │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         4 │ ok      │
│ OrderEventHandler    │ stream │ bookshelf::order         │   0 │       - │       0 │   - │         4 │ ok      │
│ BookReportHandler    │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         3 │ ok      │
│ BookCommandHandler   │ stream │ bookshelf::book:command  │   0 │       - │       0 │   - │         4 │ ok      │
│ OrderCommandHandler  │ stream │ bookshelf::order:command │   0 │       - │       0 │   - │         4 │ ok      │
│ BookCatalogProjector │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         4 │ ok      │
│ OutboxProcessor      │ outbox │ default → default        │ 626 │       - │     626 │   - │         - │ lagging │
└──────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴─────────┘

7 subscription(s), 6 ok, 1 lagging, total lag: 626
```

The Lag column of a handler counts the primary lane only. A lag of zero means
that the handler has read every message in the primary lane. Production events
that still wait in the outbox, or that arrive during a backfill batch, can
still wait. The `OutboxProcessor` row counts the import's events that wait in
the outbox. The event handlers and the projector on `bookshelf::book` consume
the backfill lane, `bookshelf::book:backfill`, at their own pace. The `lag`
field of each consumer group shows how far each one is behind on that lane:

```shell
$ redis-cli XINFO GROUPS bookshelf::book:backfill
```

## Priority Levels

| Level | Value | Use Case |
|-------|-------|----------|
| `BULK` | -100 | Data migrations, large imports |
| `LOW` | -50 | Background tasks, non-urgent updates |
| `NORMAL` | 0 | Standard production traffic (default) |
| `HIGH` | 50 | Time-sensitive operations |
| `CRITICAL` | 100 | System-critical operations |

## What We Built

- **Priority lanes** for isolating bulk operations from production
  traffic.
- A **bulk import script** using `processing_priority(Priority.BULK)`.
- Understanding of how a stream subscription reads the primary lane
  before the backfill lane.

That completes Part IV. The bookstore now has full production operations:
message tracing, dead-letter queue management, monitoring, and bulk
import support. In the next chapter, we will tackle advanced patterns
starting with process managers.

## Full Source

??? example "bookshelf.py after chapter 19"

    ```python
    --8<-- "guides/getting-started/tutorial/ch19/domain.py:full"
    ```

## Next

[Chapter 20: Orchestrating Multi-Step Workflows with Process Managers →](20-process-managers.md)
