# Snapshots

ES

Here is how to set when Protean writes a snapshot of an event-sourced aggregate, write one yourself, and replace one that no longer fits the class. To learn what a snapshot holds and when a load uses it, see [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#snapshots).

## Set the snapshot threshold

Set the number of new events after which a load writes a snapshot, in `domain.toml`:

```
snapshot_threshold = 50
```

Choose a lower number for an aggregate that you load often, or whose `@apply` methods are slow. Choose a higher number when the aggregate's serialized state is large. The setting applies to every event-sourced aggregate of the domain. [`snapshot_threshold`](https://docs.proteanhq.com/dev/reference/configuration/#snapshot_threshold) states the default and the counting rule.

## Create a snapshot by hand

Create one after a data migration or a bulk import of events, or before the first load of a long stream. A snapshot that you create ignores the threshold.

The examples use this event-sourced `Account`, with one account `acc-001` that has three events:

```
from protean import Aggregate, Domain, Event, apply
from protean.fields import auto

domain = Domain(name="Banking")


class AccountOpened(Event, part_of="Account"):
    account_id: str
    holder: str


class MoneyDeposited(Event, part_of="Account"):
    account_id: str
    amount: float


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    holder: str
    balance: float = 0.0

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

From Python:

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

From the command line:

```
# Single aggregate instance
protean snapshot create --domain=myapp --aggregate=Account --identifier=acc-001

# All instances of one aggregate
protean snapshot create --domain=myapp --aggregate=Account

# All event-sourced aggregates in the domain
protean snapshot create --domain=myapp
```

## Schedule the snapshots

To write snapshots outside a load, run the command as a cron job:

```
# Nightly snapshot refresh
0 2 * * * protean snapshot create --domain=myapp
```

## Replace stale snapshots after a schema change

A snapshot written before you renamed, removed or added a required field no longer builds the aggregate. The next load discards it and replays the events. When the number of replayed events reaches the threshold, that load also writes a new snapshot. [A load discards a snapshot that does not fit the class](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#discarded-snapshots) lists every case.

1. Before you add a field to an aggregate whose streams you [prune](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune), give it a constant default, or make it optional with no factory. Set its value from an event. The existing snapshots then still load. Otherwise a load of a pruned stream raises `ObjectNotFoundError`, because the early events are gone.

1. Before you add a required field, make sure an event sets it. Otherwise the load raises [`ValidationError`](#aggregates-that-fail-their-checks).

1. After you deploy the change, write new snapshots:

   ```
   protean snapshot create --domain=myapp --aggregate=Account
   ```

   Without this step, an aggregate with fewer events than the threshold discards its snapshot again on each load. So does an `at_version` query for the snapshot's version or a later one.

1. Watch the [`protean.snapshot`](https://docs.proteanhq.com/dev/reference/logging/#proteansnapshot) log channel for warnings that repeat. When a field holds an object of a subclass with an added field, declare the added field on the field's own class.

## Fix an aggregate that fails its checks

Protean [checks a rebuilt aggregate](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#checks-on-a-rebuilt-aggregate) after its last event. When a field or a `post` invariant fails, a load and `create_snapshot()` raise `ValidationError`.

1. Read the message of the `ValidationError`. It names the failing fields. After a bulk run, find the warnings in the log. Each one names the aggregate and the identifier that the run skipped.
1. Correct the events or the code. When the events leave a required field unset, follow [the migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-19/#an-event-sourced-rebuild-checks-the-state-after-the-last-event).
1. Create the snapshot again.

______________________________________________________________________

See also

**Concept overview:** [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md): How events, snapshots and past states fit together.

- [Snapshot CLI Reference](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md): Full CLI command documentation.
- [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/index.md): Configuring the event store provider.
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Load an event-sourced aggregate at an earlier version or time.
