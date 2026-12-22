# Chapter 19: The Great Migration, Run on Priority Lanes

Fidelis acquires another bank and must migrate 2 million historical
accounts. Running the migration through the normal pipeline would starve
real-time production traffic: the events from existing customers' deposits and
withdrawals would queue behind millions of migration events.

**Priority lanes** solve this by separating production traffic from bulk
operations.

## The Problem

Without priority lanes, the migration floods the event stream:

```
Redis Stream (fidelis::account):
  [migration] [migration] [migration] [deposit] [migration] [migration] ...
```

A customer's deposit waits behind thousands of migration events. Response times spike. The support team gets angry calls.

## Configuring Priority Lanes

Add to `domain.toml`:

```toml
[server.priority_lanes]
enabled = true
threshold = 0          # Events with priority < 0 go to backfill
backfill_suffix = "backfill"
```

With this configuration, Protean creates **two streams** per category:

- **Primary**: `fidelis::account`, production traffic
- **Backfill**: `fidelis::account:backfill`, bulk/migration traffic

The `StreamSubscription` always drains the primary stream first. Backfill
events are processed only when the primary is empty.

Priority lanes route events that a stream subscription reads. The outbox
records each event's priority and publishes the event to the matching stream.
Commands do not go through the outbox, so they have no lane. The chapter's code
processes commands synchronously and leaves events asynchronous, with these lines
before `domain.init()`:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch19/domain.py:sync_commands"
```

The outbox lives in the default database. The in-memory database loses the
outbox when `python fidelis.py` exits. The server then rebuilds the missing
rows from the event store with the default priority, and every event lands on
the primary stream. Give the outbox a database the server can read. Add this
table to `domain.toml`:

```toml
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///fidelis.db"
```

Install the SQLite adapter and create the tables:

```shell
$ pip install "protean[sqlite]"
$ protean db setup --domain=fidelis
Database tables created successfully.
```

## The Priority Enum

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch19/domain.py:priority_enum"
```

Events with priority **below the threshold** (default: 0) are routed to
the backfill stream. Everything else goes to the primary stream.

## Running the Migration

Wrap bulk operations in the `processing_priority()` context manager:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch19/domain.py:migrate_legacy_accounts"
```

Every event raised by a command within the `processing_priority(Priority.BULK)`
context carries the `BULK` priority, and the outbox publishes it to the
backfill stream. The server reads production messages from the primary stream
first.

## Nested Priorities

Contexts nest. The innermost wins:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch19/domain.py:nested_priorities"
```

## Per-Command Priority

You can also set priority on individual commands:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch19/domain.py:per_command_priority"
```

## Monitoring the Migration

Save the Full Source below as `fidelis.py` and run it. It opens an account,
makes one production deposit and three migration deposits:

```shell
$ python fidelis.py
[NORMAL] Account opened: 6ac53a94-8297-4338-bbd8-ccebff4239be
[NORMAL] Deposit of $1,000.00 made
[BULK] Deposit of $100.00 made
[BULK] Deposit of $200.00 made
[BULK] Deposit of $150.00 made

Final balance: $6450.00

All checks passed!
```

Start the server with `protean server --domain=fidelis`. The
`NotificationHandler` prints each deposit it receives:

```
  [NOTIFY] Deposit of $1000.00 (paycheck)
  [NOTIFY] Deposit of $100.00 (migration-batch-001)
  [NOTIFY] Deposit of $200.00 (migration-batch-002)
  [NOTIFY] Deposit of $150.00 (migration-batch-003)
```

`protean subscriptions status` reports the primary streams:

```shell
$ protean subscriptions status --domain=fidelis
                                              Subscriptions: fidelis
┏━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ Handler               ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status ┃
┡━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ NotificationHandler   │ stream │ fidelis::account         │   0 │       - │       0 │   - │         1 │ ok     │
│ AccountCommandHandler │ stream │ fidelis::account:command │   0 │       - │       0 │   - │         1 │ ok     │
│ OutboxProcessor       │ outbox │ default → default        │   0 │       - │       0 │   - │         - │ ok     │
└───────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴────────┘

3 subscription(s), 3 ok
```

Track the backfill stream with Redis. The `lag` field counts the migration
events the handler has not yet received:

```shell
$ docker exec fidelis-redis redis-cli XINFO GROUPS fidelis::account:backfill
name
fidelis.NotificationHandler
consumers
1
pending
0
last-delivered-id
1797911281857-0
entries-read
3
lag
0
```

During a real migration the backfill lag falls over hours, as the server
processes migration events whenever the primary stream is empty.

## How the Engine Processes

The `StreamSubscription` polling cycle:

1. **Read from primary stream** (non-blocking)
2. If messages found → process them, go to step 1
3. If primary is empty → **one blocking read on both streams** (1s
   max)
4. Process the primary messages from that read, then the backfill
   messages, and go to step 1

Production traffic always takes precedence. The backfill stream is only
touched when production is idle.

## What We Built

- **Priority lanes** with primary and backfill streams.
- **`processing_priority(Priority.BULK)`** context manager for bulk
  operations.
- **Per-command priority** with `domain.process(..., priority=...)`.
- **Nested priority contexts** for mixed workloads.
- Production traffic isolation during large migrations.

That completes Part IV. The platform now has fact
events, message tracing, DLQ management, monitoring, and priority lanes.
In Part V, we learn to operate the complete system.

## Full Source

??? example "fidelis.py after chapter 19"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch19/domain.py:full"
    ```

## Next

[Chapter 20: Rebuilding the World →](20-rebuilding-projections.md)
