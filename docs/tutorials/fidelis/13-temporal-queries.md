# Chapter 13: Looking Back in Time

A regulatory inquiry arrives: "What was account ACC-7742's balance on March
15th at 4:00 PM?" This is not about the current balance. It is about the
balance at a specific moment in the past.

Event Sourcing makes this possible. Because we have the complete event
history, we can reconstruct the aggregate at **any historical point**.

## Querying by Version

Use `at_version` to reconstruct the aggregate after a specific event:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch13/domain.py:at_version"
```

The repository of an event-sourced aggregate is an `EventSourcedRepository`,
and its `get()` takes `at_version` and `as_of`. `repository_for()` is annotated
to return a `Repository`, so the `cast` tells the type checker which class it
is.

Versions are 0-indexed. `at_version=0` gives you the state after the
first event (the creation event). `at_version=5` gives you the state
after the sixth event.

## Querying by Timestamp

Use `as_of` to reconstruct the aggregate at a specific point in time:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch13/domain.py:as_of"
```

Protean filters events by their timestamp, including only events
written on or before the requested time.

!!! note
    `at_version` and `as_of` are **mutually exclusive**. You cannot
    use both in the same query.

## Temporal Aggregates Are Read-Only

Historical state must not be modified. Protean enforces this:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch13/domain.py:read_only"
```

When an aggregate is loaded with `at_version` or `as_of`, it is marked as
**temporal**. Any attempt to call `raise_()` raises `IncorrectUsageError`. This
is a safety mechanism. You should never raise new events on a historical view.

## Interaction with Snapshots

Temporal queries work with snapshots:

- **`at_version`**: If a snapshot exists before the target version,
  Protean loads the snapshot and replays only the events between the
  snapshot and the target.
- **`as_of`**: Snapshots are not used (they may contain events after
  the target timestamp). Events are replayed from the beginning. A stream
  that
  [`protean eventstore prune`](../../reference/cli/data/eventstore.md#protean-eventstore-prune)
  has trimmed is the exception. There, `as_of` loads the version of the last
  kept event written by the target time, as `at_version` does.

## Exploring Event History with the CLI

Save the Full Source below as `fidelis.py` and run it. It opens an account,
makes four transactions and queries the account's past:

```shell
$ python fidelis.py
Account opened: 8f89ac8a-6282-4e51-b95c-b78cfb27234f

Current balance: $1500.00 (version 4)
Balance at version 2: $1700.00
Balance on December 22: $1700.00
Cannot raise events on a temporally-loaded aggregate. Temporal aggregates are read-only.

All checks passed!
```

The `protean events history` command shows the timeline of that account. Use
the account ID your run printed:

```shell
$ protean events history --aggregate=Account --id=8f89ac8a-6282-4e51-b95c-b78cfb27234f --domain=fidelis
                           Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f)
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Version ┃ Type                      ┃ Time                ┃ Data Keys                            ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│       0 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:44:05 │ account_id, holder_name,             │
│         │                           │                     │ account_number, opening_deposit      │
│       1 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       2 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       3 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
└─────────┴───────────────────────────┴─────────────────────┴──────────────────────────────────────┘

Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f): 5 event(s), current version: 4
```

Add `--data` to print each event's payload after the table:

```shell
$ protean events history --aggregate=Account --id=8f89ac8a-6282-4e51-b95c-b78cfb27234f --data --domain=fidelis
       Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f)
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Version ┃ Type                      ┃ Time                ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│       0 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:44:05 │
│       1 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
│       2 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
│       3 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:44:05 │
│       4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
└─────────┴───────────────────────────┴─────────────────────┘

Event 0 (Fidelis.AccountOpened.v1):
{
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f",
  "holder_name": "Alice Johnson",
  "account_number": "ACC-001",
  "opening_deposit": 1000.0
}

Event 1 (Fidelis.DepositMade.v1):
{
  "amount": 500.0,
  "reference": "paycheck",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 2 (Fidelis.DepositMade.v1):
{
  "amount": 200.0,
  "reference": "refund",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 3 (Fidelis.WithdrawalMade.v1):
{
  "amount": 500.0,
  "reference": "rent",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 4 (Fidelis.DepositMade.v1):
{
  "amount": 300.0,
  "reference": "freelance",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f): 5 event(s), current version: 4
```

This history helps with debugging. You can see exactly what happened to an
aggregate and when.

## What We Built

- **`repo.get(id, at_version=N)`**: Reconstruct at a specific version.
- **`repo.get(id, as_of=datetime)`**: Reconstruct at a specific
  timestamp.
- **Read-only temporal aggregates** that prevent accidental mutations.
- **Event history CLI** for exploring an aggregate's timeline.

Temporal queries are a capability unique to Event Sourcing. Traditional CRUD
systems cannot answer "what was the state at time T?" without
complex auditing infrastructure. With Event Sourcing, it is a one-line
query.

## Full Source

??? example "fidelis.py after chapter 13"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch13/domain.py:full"
    ```

## Next

[Chapter 14: Connecting to the Outside World →](14-connecting-outside-world.md)
