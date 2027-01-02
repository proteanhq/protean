# Running Data Migrations with Priority Lanes

## The Problem

Every growing system eventually needs to backfill data: adding a new field to existing records, enriching records from an external source, or recalculating derived values after a business rule change. In a CQRS system with asynchronous event processing, these migrations are not simple database updates. Each record change produces domain events that flow through the same pipeline as production traffic.

Consider this scenario: your e-commerce platform has been running for months. You need to backfill a `loyalty_tier` field onto 500,000 existing customer records. The migration script loads each customer, sets the tier, and saves, producing 500,000 `LoyaltyTierAssigned` events.

Those events flood the same Redis Stream as the real-time customer registration, order placement, and payment confirmation events. The Engine processes them in FIFO order (first in, first out). Production events now wait until the Engine has processed half a million migration events. A customer who just placed an order waits minutes (or longer) for their confirmation because the projector is busy processing backfill events.

```
Without priority lanes:

  Production event ──┐
  Migration event  ──┤
  Migration event  ──┤──► Single Redis Stream ──► [Processed in FIFO order]
  Production event ──┤      "identity::customer"   Migration events block
  Migration event  ──┘                              production traffic
```

You could pause the migration, wait for production to catch up, and resume in small batches, but this is manual, error-prone, and slow. You could run the migration at 3 AM, but that only works if your traffic has a quiet window.

The root issue is that **migration events and production events are treated identically**, even though they have fundamentally different urgency profiles.

______________________________________________________________________

## The Pattern

Route migration events to a separate backfill lane that the Engine processes only when production work is idle. This way, migrations run continuously at full speed without ever delaying a production event.

Tag migration commands with a low priority, and let the infrastructure route them accordingly.

```
With priority lanes:

  Production events ──► Outbox(priority=0)  ──► "identity::customer"           ──► [Drained first]
                                                                                     Non-blocking read
                                                                                          │
  Migration events  ──► Outbox(priority=-50) ──► "identity::customer:backfill" ──► [Drained when idle]
                                                                                     Only when primary empty
```

The migration script does not need to know about streams, consumer groups, or the Engine's scheduling strategy. It only needs to mark its work as low priority. The framework handles the rest.

______________________________________________________________________

## How Protean Supports It

The `processing_priority()` context manager tags the commands in its block, and the events they produce carry that priority into the outbox. The outbox publishes low-priority events to the backfill stream, and the Engine reads that stream only when the primary one is empty. The handlers stay as they are.

A production event can still wait for one backfill batch that is already in progress. See [How Priority Lanes Work](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/#how-priority-lanes-work) for the mechanism and [Priority Levels](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/#priority-levels) for the values.

______________________________________________________________________

## Applying the Pattern

[Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md) gives the steps:

- **Configuration:** Turn the lanes on and give the outbox a durable database in [Enable Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/#enable-priority-lanes).
- **Script:** Backfill a field on every customer in [Write the migration script](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/#write-the-migration-script).
- **Run:** Do a dry run, then the real run, in [Run the script](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/#run-the-script).
- **Monitoring:** Follow the lag of both streams in [Verify That Routing Works](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/#verify-that-routing-works).

______________________________________________________________________

## Anti-Patterns

### Running migrations directly against the database

```
# fragment
# BAD: Bypasses the domain model entirely
db.execute("UPDATE customers SET loyalty_tier = 'gold' WHERE ...")
```

This skips domain events, projections, and any downstream side effects. The read model will not be updated. Event-sourced aggregates will have no record of the change. Direct database writes work for truly schema-only changes, but any migration that changes domain state should go through `domain.process()`.

### Running migrations during a maintenance window "because it's simpler"

Taking the system offline to run a migration avoids the priority lane problem but creates a different one: downtime. For systems that need to stay available, priority lanes let you run migrations during normal operation. The added complexity is minimal, a single `with processing_priority(Priority.LOW):` wrapper.

### Parallelizing migration scripts without coordination

Running multiple migration script processes simultaneously can cause contention on the same aggregates. If two processes try to update the same customer concurrently, one will fail with an optimistic concurrency error. Run migration scripts sequentially, or partition the data so each process handles a disjoint subset.

______________________________________________________________________

## When Not to Use

- **Small datasets**: If the migration processes fewer events than the Engine can handle in a few seconds, priority lanes add no value. run the script and let the events flow through the normal pipeline.
- **Schema-only migrations**: If you are adding a column, changing an index, or altering table structure without changing domain state, use database migration tools directly. Priority lanes are for domain-level data changes that produce events.
- **Migrations requiring strict ordering with production**: If migration events must be interleaved with production events in a specific order, priority lanes will break that ordering. The two-lane system intentionally allows production events to jump ahead of migration events.

______________________________________________________________________

## Summary

| Aspect                 | Without Priority Lanes                      | With Priority Lanes                                 |
| ---------------------- | ------------------------------------------- | --------------------------------------------------- |
| **Migration events**   | Share the production stream                 | Routed to a separate backfill stream                |
| **Production latency** | Degrades proportionally to migration volume | Can wait for one backfill batch already in progress |
| **Handler changes**    | None                                        | None                                                |
| **Script changes**     | None                                        | Wrap in `processing_priority(Priority.LOW)`         |
| **Monitoring**         | One stream to watch                         | Two streams to watch                                |
| **Ordering**           | Global FIFO                                 | Per-lane FIFO; production events processed first    |

______________________________________________________________________

Related reading

**Guide:** [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): How to enable and configure priority lanes.

**Concept:** [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md): How priority lanes work, configuration options, and ordering guarantees.

**Related patterns:**

- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): If migration events produce events with an outdated schema, upcasters can transform them.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Each migration command modifies one aggregate per transaction, consistent with this pattern.
