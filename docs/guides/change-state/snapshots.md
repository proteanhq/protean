# Snapshots

<span class="pathway-tag pathway-tag-es">ES</span>

Here is how to set when Protean writes a snapshot of an event-sourced aggregate, write
one yourself, and replace one that no longer fits the class. To learn what a snapshot
holds and when a load uses it, see
[Event Sourcing](../../concepts/architecture/event-sourcing.md#snapshots).

## Set the snapshot threshold

Set the number of new events after which a load writes a snapshot, in `domain.toml`:

```toml
snapshot_threshold = 50
```

Choose a lower number for an aggregate that you load often, or whose `@apply` methods
are slow. Choose a higher number when the aggregate's serialized state is large. The
setting applies to every event-sourced aggregate of the domain.
[`snapshot_threshold`](../../reference/configuration/index.md#snapshot_threshold)
states the default and the counting rule.

## Create a snapshot by hand

Create one after a data migration or a bulk import of events, or before the first load
of a long stream. A snapshot that you create ignores the threshold.

The examples use this event-sourced `Account`, with one account `acc-001` that has
three events:

```python
--8<-- "guides/change-state/snapshots/001/domain.py:aggregate"
```

From Python:

```python
--8<-- "guides/change-state/snapshots/001/domain.py:manual"
```

From the command line:

```bash
# Single aggregate instance
protean snapshot create --domain=myapp --aggregate=Account --identifier=acc-001

# All instances of one aggregate
protean snapshot create --domain=myapp --aggregate=Account

# All event-sourced aggregates in the domain
protean snapshot create --domain=myapp
```

## Schedule the snapshots

To write snapshots outside a load, run the command as a cron job:

```bash
# Nightly snapshot refresh
0 2 * * * protean snapshot create --domain=myapp
```

## Replace stale snapshots after a schema change {#snapshots-and-schema-changes}

A snapshot written before you renamed, removed or added a required field no longer
builds the aggregate. The next load discards it and replays the events. When the number
of replayed events reaches the threshold, that load also writes a new snapshot.
[A load discards a snapshot that does not fit the class](../../concepts/architecture/event-sourcing.md#discarded-snapshots)
lists every case.

1. Before you add a field to an aggregate whose streams you
   [prune](../../reference/cli/data/eventstore.md#protean-eventstore-prune), give it a
   constant default, or make it optional with no factory. Set its value from an event.
   The existing snapshots then still load. Otherwise a load of a pruned stream raises
   `ObjectNotFoundError`, because the early events are gone.
2. Before you add a required field, make sure an event sets it. Otherwise the load
   raises [`ValidationError`](#aggregates-that-fail-their-checks).
3. After you deploy the change, write new snapshots:

    ```bash
    protean snapshot create --domain=myapp --aggregate=Account
    ```

    Without this step, an aggregate with fewer events than the threshold discards its
    snapshot again on each load. So does an `at_version` query for the snapshot's version
    or a later one.

4. Watch the [`protean.snapshot`](../../reference/logging.md#proteansnapshot) log
   channel for warnings that repeat. When a field holds an object of a subclass with an
   added field, declare the added field on the field's own class.

## Fix an aggregate that fails its checks {#aggregates-that-fail-their-checks}

Protean [checks a rebuilt aggregate](../../concepts/architecture/event-sourcing.md#checks-on-a-rebuilt-aggregate)
after its last event. When a field or a `post` invariant fails, a load and
`create_snapshot()` raise `ValidationError`.

1. Read the message of the `ValidationError`. It names the failing fields. After a bulk
   run, find the warnings in the log. Each one names the aggregate and the identifier
   that the run skipped.
2. Correct the events or the code. When the events leave a required field unset, follow
   [the migration guide](../migration/v0-19.md#an-event-sourced-rebuild-checks-the-state-after-the-last-event).
3. Create the snapshot again.

---

!!! seealso "See also"
    **Concept overview:** [Event Sourcing](../../concepts/architecture/event-sourcing.md): How events, snapshots and past states fit together.

    - [Snapshot CLI Reference](../../reference/cli/data/snapshot.md):
      Full CLI command documentation.
    - [Event Store Setup](./event-store-setup.md):
      Configuring the event store provider.
    - [Temporal Queries](./temporal-queries.md):
      Load an event-sourced aggregate at an earlier version or time.
