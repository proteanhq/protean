# Chapter 17: The Event Store as a Database

We have been working with events through aggregates, projections, and
handlers for the entire tutorial. But we have never looked at the event
store directly. Now we explore it as a database, reading raw events, viewing
statistics, searching by type, and understanding the stream naming conventions.

## Starting with an Empty Event Store

This chapter's output counts only the events its own script writes, so empty
the event store first. Remove the `fidelis-message-db` container, which
deletes the events of the earlier chapters, and start a new one:

```shell
docker rm -f fidelis-message-db
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

## Reading Events from a Stream

Save the Full Source below as `fidelis.py` and run it. It opens two accounts,
each with a deposit and a withdrawal:

```shell
$ python fidelis.py
Account ACC-001 opened: a39bd011-6447-4650-b061-6da8e4163c96
Account ACC-002 opened: fae6acb0-c3e8-4d1d-af2e-34cb07b340f1
```

The new Message DB container takes a few seconds to start. If the script cannot
connect to it, wait a few seconds and run the script again.

View the events of the first account. Use the account ID your run printed:

```shell
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                                  ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴────────────────────────────────────────────┘

Showing 3 event(s) from position 0
```

Add `--data` to see full payloads:

```shell
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --data --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │
└──────────┴────────────┴───────────────────────────┴─────────────────────┘

Event 0 (Fidelis.AccountOpened.v1):
{
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96",
  "holder_name": "Alice Johnson",
  "account_number": "ACC-001",
  "opening_deposit": 1000.0
}

Event 1 (Fidelis.DepositMade.v1):
{
  "amount": 500.0,
  "reference": "paycheck",
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96"
}

Event 2 (Fidelis.WithdrawalMade.v1):
{
  "amount": 200.0,
  "reference": "rent",
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96"
}

Showing 3 event(s) from position 0
```

Use `--from` and `--limit` for pagination:

```shell
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --from=1 --limit=2 --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                     ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴───────────────────────────────┘

Showing 2 event(s) from position 1
```

## Reading Category Streams

Omit the instance ID to read across all accounts:

```shell
$ protean events read "fidelis::account" --limit=10 --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                                  ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        0 │          8 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │         10 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │         12 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴────────────────────────────────────────────┘

Showing 6 event(s) from position 0
```

This returns events from all account instances, ordered by
`global_position`.

## Stream Naming Conventions

| Stream | Pattern | Example |
|--------|---------|---------|
| Instance stream | `{domain}::{category}-{id}` | `fidelis::account-acc-001` |
| Category stream | `{domain}::{category}` | `fidelis::account` |
| Command stream | `{domain}::{category}:command-{id}` | `fidelis::account:command-acc-001` |
| Snapshot stream | `{domain}::{category}:snapshot-{id}` | `fidelis::account:snapshot-acc-001` |
| Fact event stream | `{domain}::{category}-fact-{id}` | `fidelis::account-fact-acc-001` |

The stream category is derived from the aggregate's class name
(lowercased, underscored).

## Domain-Wide Statistics

```shell
$ protean events stats --domain=fidelis
┏━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Aggregate     ┃ Stream Category         ┃ ES? ┃ Instances ┃ Events ┃ Latest Type               ┃ Latest Time         ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ Account       │ fidelis::account        │ Yes │         2 │      6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │
│ DefaultOutbox │ fidelis::default_outbox │ No  │         0 │      0 │ -                         │ -                   │
│ MemoryOutbox  │ fidelis::memory_outbox  │ No  │         0 │      0 │ -                         │ -                   │
└───────────────┴─────────────────────────┴─────┴───────────┴────────┴───────────────────────────┴─────────────────────┘

Total: 6 event(s) across 2 aggregate instance(s)
```

This gives you a high-level view of the event store: the aggregates, their
event counts, and the latest activity. The `DefaultOutbox` and `MemoryOutbox`
rows are the outbox aggregates Protean registers for itself. They hold no events.

## Searching by Event Type

Find all events of a specific type:

```shell
$ protean events search --type=DepositMade --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                  ┃ Stream                 ┃ Time                ┃ Data Keys             ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│        1 │          4 │ Fidelis.DepositMade.… │ fidelis::account-a39b… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │         10 │ Fidelis.DepositMade.… │ fidelis::account-fae6… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
└──────────┴────────────┴───────────────────────┴────────────────────────┴─────────────────────┴───────────────────────┘

Found 2 event(s) matching type 'DepositMade'
```

Searches support partial matching and are case-insensitive. A search for
`deposit` also finds the `MakeDeposit` commands in the command streams:

```shell
$ protean events search --type=deposit --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                  ┃ Stream                 ┃ Time                ┃ Data Keys             ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          3 │ Fidelis.MakeDeposit.… │ fidelis::account:comm… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │          4 │ Fidelis.DepositMade.… │ fidelis::account-a39b… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        0 │          9 │ Fidelis.MakeDeposit.… │ fidelis::account:comm… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │         10 │ Fidelis.DepositMade.… │ fidelis::account-fae6… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
└──────────┴────────────┴───────────────────────┴────────────────────────┴─────────────────────┴───────────────────────┘

Found 4 event(s) matching type 'deposit'
```

## Event Store Positions

Two position numbers appear in event listings:

- **Position**: The event's index within its specific stream
  (0-indexed). This is the aggregate's version number.
- **Global Position**: A monotonically increasing counter across the
  **entire** event store. This establishes a total ordering of all
  events, regardless of which aggregate they belong to.

Global position is critical for projection rebuilding (events must be
replayed in global order) and for subscription position tracking.

## Memory vs. MessageDB

The memory event store keeps events inside one process and loses them when the
process exits. It suits tests. Each `protean events` command reads the event
store from a new process, so these commands need a persistent event store
such as **MessageDB**, a PostgreSQL-based event store.

The MessageDB event store comes with the `message-db` extra:

```shell
pip install "protean[shell,redis,message-db]"
```

```toml
[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"
```

MessageDB provides:

- Persistent storage with PostgreSQL durability
- Optimistic concurrency control
- Efficient category reads and stream queries
- SQL access for ad-hoc analysis

The domain code does not change, only the configuration.

## What We Built

- **`protean events read`** for reading raw events from streams.
- **`protean events stats`** for domain-wide statistics.
- **`protean events search`** for finding events by type.
- Understanding of **stream naming conventions**.
- Understanding of **position** vs. **global position**.
- **Memory** vs. **MessageDB** event store adapters.

The event store is not just an implementation detail. It is a database of facts
about your business. When you query the event store directly, you can debug
problems and analyze your data.

## Full Source

??? example "fidelis.py after chapter 17"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch17/domain.py:full"
    ```

## Next

[Chapter 18: The Full Picture →](18-the-full-picture.md)
