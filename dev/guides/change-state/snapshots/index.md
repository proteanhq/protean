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

When you change an event-sourced aggregate's fields, a snapshot written before the change may no longer match the class. When you rename a field, remove one, or add a required one, the stored snapshot no longer matches the current schema. Protean can then no longer construct the aggregate from that snapshot. A snapshot whose values break a field check or a `post` invariant is discarded in the same way, and so is a snapshot with no `_version`. Protean also discards a snapshot that has no key for a field with a `default_factory` other than `list`, `set` or `dict`, because the factory could give another value on each load. The rule covers the fields of child entities and value objects too.

Protean handles this on load. It reads the snapshot first. When the snapshot no longer constructs the aggregate, Protean discards the snapshot and rebuilds the aggregate from the event stream, the authoritative record. When no event sets a new required field, the load raises [`ValidationError`](#aggregates-that-fail-their-checks). Once the replayed event count reaches the threshold, a fresh snapshot in the current schema replaces the stale one, so later loads are fast again.

On a pruned stream the early events are gone, so the load raises `ObjectNotFoundError` instead. When you add a field to an aggregate whose streams you prune, give it a constant default, or make it optional with no factory. Set its value from an event. The existing snapshots then still load.

Protean discards and logs a stale snapshot again on each load in these cases:

- **Query at a version:** An `at_version` query asks for a version at or above the snapshot version.
- **Short stream:** The aggregate holds fewer events than the threshold.
- **Failed checks:** The aggregate [fails its checks](#aggregates-that-fail-their-checks), so the load raises and writes no snapshot.
- **Object of a subclass:** A field holds an object of a subclass that adds a field to the declared class. The declared class refuses the added field in the snapshot.

`protean snapshot create` or `domain.create_snapshots(YourAggregate)` stops the repeat in the first two cases. An aggregate that fails its checks needs corrected events or code first. For an object of a subclass, declare the added field on the field's own class. A field declared with `ValueObject(...)` stores only the fields of its declared class, so a load from a snapshot gives an object of that class. On a stream that holds every position from 0, an `as_of` query never reads snapshots, so it neither uses nor discards them.

Each discard is logged as a WARNING on the [`protean.snapshot`](https://docs.proteanhq.com/dev/reference/logging/#proteansnapshot) channel, with the aggregate name, its identifier, and the reason the snapshot was rejected.

______________________________________________________________________

## `Reference` links in a snapshot

A snapshot holds the link of each `Reference` field, such as `customer_id`, on the aggregate and on its child entities. It leaves out a child entity's optional link to its parent, because the parent sets that link on load.

A snapshot stores a `UUID` link as text. When an `@apply` method sets a link to a `UUID` object, a replay of the events gives a `UUID`, and a load from a snapshot gives a `str`. Set the link to text in the `@apply` method to get a `str` on both paths.

A snapshot written before 0.19 holds no links. A load from it gives `None` in an optional link, unless a later event sets it, and logs no warning. A snapshot that such a load writes still lacks the link. Protean discards a snapshot that lacks a required link, and replays the stream. To restore an optional link, rebuild the snapshot with `protean snapshot create`.

______________________________________________________________________

## Aggregates that fail their checks

Protean checks a rebuilt aggregate once, after the last event. The check covers every field and every `post` invariant, child entities included. A load of an aggregate that fails raises `ValidationError` and writes no snapshot. `create_snapshot()` does the same. When an invariant raises another error, such as `TypeError`, both raise that error.

A bulk run skips each aggregate that fails. It logs one warning with the aggregate name, the identifier and the error, and leaves the aggregate out of the count. It also skips an aggregate whose invariant raises an error other than `ValidationError`, and the warning then holds the traceback.

To fix an aggregate whose events leave a required field unset, see [the migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-19/#an-event-sourced-rebuild-checks-the-state-after-the-last-event).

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
