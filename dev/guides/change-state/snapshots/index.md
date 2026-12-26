# Snapshots

ES

As event-sourced aggregates accumulate events, loading them requires replaying every event from the beginning. Snapshots periodically store the aggregate's full state, so loading only needs to replay events since the last snapshot.

______________________________________________________________________

## How snapshots work

1. When loading an aggregate, Protean checks for a snapshot in the snapshot stream (`{category}:snapshot-{id}`)
1. If a snapshot exists, the aggregate is initialized from the snapshot and only post-snapshot events are replayed
1. After replaying the events, the load writes a fresh snapshot if enough new events exist, as the [snapshot threshold](#configuration) sets

Snapshots are an optimization. They are never the source of truth. The event stream is authoritative. You can delete all snapshots and rebuild them at any time, unless [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has deleted the events a snapshot covers. On a pruned stream the snapshot holds the only record of those events. Without it, a load raises `ObjectNotFoundError` and `protean snapshot create` cannot rebuild it.

______________________________________________________________________

## Snapshots and schema changes

When you change an event-sourced aggregate's fields, a snapshot written before the change may no longer match the class. When you rename a field, remove one, or add a required one, the stored snapshot no longer matches the current schema. Protean can then no longer construct the aggregate from that snapshot. A snapshot whose values break a field check or a `post` invariant is discarded in the same way, and so is a snapshot with no `_version`.

Protean handles this on load. It reads the snapshot first. When the snapshot no longer constructs the aggregate, Protean discards the snapshot and rebuilds the aggregate from the event stream, the authoritative record. On a pruned stream the early events are gone, so the load raises `ObjectNotFoundError` instead. Once the replayed event count reaches the threshold, a fresh snapshot in the current schema replaces the stale one, so later loads are fast again.

In two cases, Protean discards and logs a stale snapshot again on each load without writing a fresh one. The first is an `at_version` query whose requested version is at or above the snapshot version. The second is an aggregate holding fewer events than the threshold. Rebuild with `protean snapshot create` or `domain.create_snapshots(YourAggregate)` to stop the repeat. On a stream that holds every position from 0, an `as_of` query never reads snapshots, so it neither uses nor discards them.

Each discard is logged as a WARNING on the [`protean.snapshot`](https://docs.proteanhq.com/dev/reference/logging/#proteansnapshot) channel, with the aggregate name, its identifier, and the reason the snapshot was rejected.

______________________________________________________________________

## `Reference` links in a snapshot

A snapshot leaves out the link of a `Reference` field. An aggregate loaded from a snapshot holds `None` in an optional link, unless an event after the snapshot sets it. The load logs no warning. To keep the identifier of another aggregate in every load, declare the field as `Identifier()`.

______________________________________________________________________

## Configuration

Set the snapshot threshold globally in `domain.toml`:

```
snapshot_threshold = 50
```

A load of the latest version counts the events since the last snapshot, or all events when no usable snapshot exists. It writes a new snapshot when the count meets or exceeds this value. A load that starts from a snapshot also needs at least two new events, so after the first snapshot a threshold of 1 acts as 2. The configuration reference states the [default](https://docs.proteanhq.com/dev/reference/configuration/#snapshot_threshold).

______________________________________________________________________

## Manual snapshot creation

The examples below use this event-sourced `Account`, with one account `acc-001` that has three events:

```
from protean import Aggregate, Domain, Event, apply
from protean.fields import Float, Identifier, String

domain = Domain(name="Banking")


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    holder: String(required=True)


class MoneyDeposited(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    holder: String(required=True)
    balance: Float(default=0.0)

    @classmethod
    def open(cls, account_id: str, holder: str) -> "Account":
        account = cls(account_id=account_id, holder=holder)
        account.raise_(AccountOpened(account_id=account_id, holder=holder))
        return account

    def deposit(self, amount: float) -> None:
        self.raise_(MoneyDeposited(account_id=self.account_id, amount=amount))

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.holder = event.holder
        self.balance = 0.0

    @apply
    def deposited(self, event: MoneyDeposited) -> None:
        self.balance += event.amount


domain.init()

with domain.domain_context():
    account = Account.open("acc-001", holder="Alice")
    account.deposit(100.0)
    account.deposit(50.0)
    domain.repository_for(Account).add(account)
```

### Programmatic API

```
with domain.domain_context():
    # Snapshot a single aggregate instance
    domain.create_snapshot(Account, "acc-001")

    # Snapshot all instances of an aggregate
    count = domain.create_snapshots(Account)
    print(f"Created {count} snapshots")

    # Snapshot all event-sourced aggregates
    results = domain.create_all_snapshots()
    for name, count in results.items():
        print(f"{name}: {count} snapshots")
```

### CLI

```
# Single aggregate instance
protean snapshot create --domain=myapp --aggregate=Account --identifier=acc-001

# All instances of one aggregate
protean snapshot create --domain=myapp --aggregate=Account

# All event-sourced aggregates in the domain
protean snapshot create --domain=myapp
```

______________________________________________________________________

## Interaction with temporal queries

A temporal query creates no snapshot. See [how `at_version` and `as_of` use snapshots](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#interaction-with-snapshots).

______________________________________________________________________

## When to snapshot

Once a snapshot that fits the current class exists, a load of the latest version replays only the events after it, whatever the length of the stream. The threshold does not cap a load: when one save appends 100 events, the next load replays all 100.

| Threshold | Loads               | Snapshot writes | Choose it when                                                 |
| --------- | ------------------- | --------------- | -------------------------------------------------------------- |
| Lower     | Replay fewer events | More frequent   | You load the aggregate often, or its `@apply` methods are slow |
| Higher    | Replay more events  | Less frequent   | The aggregate's serialized state is large                      |

To write snapshots outside a load, schedule the CLI command as a cron job:

```
# Nightly snapshot refresh
0 2 * * * protean snapshot create --domain=myapp
```

______________________________________________________________________

See also

- [Snapshot CLI Reference](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md): Full CLI command documentation.
- [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/index.md): Configuring the event store provider.
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Time-travel queries for event-sourced aggregates.
