# Chapter 16: Rebuilding the World

The finance team changes their regulatory reporting requirements. The
`AccountSummary` projection needs new fields and different aggregation
logic. Rather than writing a complex data migration, we
**rebuild the projection from scratch**: truncate the existing data,
replay all events through the updated projector, and the new projection
materializes automatically.

## Starting with an Empty Event Store

This chapter's output counts only the events its own script writes, so empty
the event store first. Remove the `fidelis-message-db` container, which
deletes the events of the earlier chapters, and start a new one:

```shell
docker rm -f fidelis-message-db
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

## How Projection Rebuilding Works

1. **Discover** the projectors for the target projection
2. **Truncate** the existing projection data
3. **Read** all events from the relevant stream categories in
   `global_position` order
4. **Dispatch** each event through the projector handlers
5. **Report** the result: events processed, events skipped, errors

## Rebuilding Programmatically

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch16/domain.py:rebuild"
```

The `RebuildResult` contains:

- `projection_name`: Which projection was rebuilt
- `events_dispatched`: Number of events processed
- `events_skipped`: Events whose type could not be resolved
- `errors`: Any exceptions during processing

## Rebuilding via CLI

Save the Full Source below as `fidelis.py` and run it. It opens an account with
three transactions and rebuilds the projection in code:

```shell
$ python fidelis.py
Account b3db2c90-9b0f-46bf-a502-66b7e66e5035 created with 3 transactions
Before rebuild - Balance: $1300.00, Transactions: 3
Rebuilt 'AccountSummary': 3 events processed, 0 skipped

=== Rebuild Result ===
Projection: AccountSummary
Projectors processed: 1
Categories processed: 1
Events dispatched: 3
Events skipped: 0
Success: True

After rebuild - Balance: $1300.00, Transactions: 3

All checks passed!
```

The new Message DB container takes a few seconds to start. If the script cannot
connect to it, wait a few seconds and run the script again.

Rebuild a specific projection from the CLI:

```shell
$ protean projection rebuild --projection=AccountSummary --domain=fidelis
Rebuilt projection 'AccountSummary': 3 events processed through 1 projector(s) across 1 category/categories.
```

Rebuild all projections:

```shell
$ protean projection rebuild --domain=fidelis
  AccountSummary: 3 events processed
Rebuilt 1 projection(s), 3 total events processed.
```

Use `--batch-size` to control memory usage for large replays:

```shell
$ protean projection rebuild --projection=AccountSummary --batch-size=1000 --domain=fidelis
Rebuilt projection 'AccountSummary': 3 events processed through 1 projector(s) across 1 category/categories.
```

## Upcasters Apply Automatically

Events stored as v1 are automatically upcasted during replay. The
upcaster chain runs inside `to_domain_object()`, so the projector
always receives the current event version. Your projectors only need
to handle the latest schema.

## Skipped Events

The rebuild skips an event whose type it cannot resolve (a deprecated event
with no upcaster chain) and logs a warning instead of failing. As a result, a
single deprecated event type does not block the entire rebuild.

## When to Rebuild

| Scenario | Action |
|----------|--------|
| Projector logic changed | Rebuild affected projection |
| New projection added to existing system | Rebuild to backfill data |
| Projection data corrupted | Rebuild from events |
| Schema migration | Update projector + rebuild |
| After deploying upcasters | Rebuild if projectors use upcasted events |

!!! warning "Stop the server first"
    Stop `protean server` before rebuilding projections to avoid
    conflicts with concurrent event processing. After the rebuild,
    restart the server. It will resume from the current stream position.

## Idempotent Rebuilds

Rebuilds are idempotent. The process truncates the projection table
first, then replays from scratch. Running it twice produces the same
result. This makes rebuilds safe to retry if they fail midway.

## What We Built

- **`domain.rebuild_projection()`** for programmatic rebuilding.
- **`protean projection rebuild`** CLI for operational use.
- Automatic **upcaster integration** during replay.
- **Graceful handling** of deprecated event types.
- The confidence that projections can always be regenerated from the
  event store.

This is a fundamental advantage of Event Sourcing: the event store is
the source of truth, and all read models can be rebuilt from it at any
time.

## Full Source

??? example "fidelis.py after chapter 16"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch16/domain.py:full"
    ```

## Next

[Chapter 17: The Event Store as a Database →](17-event-store-database.md)
