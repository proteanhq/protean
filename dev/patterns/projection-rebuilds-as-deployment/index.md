# Treat Projection Rebuilds as a Deployment Strategy

## The Problem

In an event-sourced CQRS system, projections *can* be rebuilt from scratch. The event store holds the complete history, and replaying those events through a projector produces a fresh, correct read model. This is one of the main operational advantages of event sourcing: read models are disposable.

But teams rarely plan for this operationally.

Consider this scenario. A product team has been running an e-commerce platform for six months. The `OrderSummary` projection was originally designed with a `total` field. Now the business wants to display subtotal, tax, and shipping separately:

```
type OrderId = str


class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)
```

A developer trained by years of traditional database migrations usually writes an `ALTER TABLE` first:

```
ALTER TABLE order_summary ADD COLUMN subtotal FLOAT;
ALTER TABLE order_summary ADD COLUMN tax FLOAT;
ALTER TABLE order_summary ADD COLUMN shipping FLOAT;
UPDATE order_summary SET subtotal = total, tax = 0, shipping = 0;
ALTER TABLE order_summary DROP COLUMN total;
```

This works, but it throws away the defining advantage of event-sourced projections. The `OrderPlaced` events in the event store already carry subtotal, tax, and shipping data (or those values can be derived via upcasters). A rebuild would produce the correct projection with no manual data fixups.

Teams reach for `ALTER TABLE` instead of a rebuild because they have not treated rebuilds as a deployment operation in its own right. They do not know:

- **How long a rebuild takes**: Without measurement, a rebuild feels risky. Will it take 10 seconds or 10 hours?
- **How to handle the transition period**: While the old projection serves traffic, the new one needs to build in the background. Without a plan, the team faces a choice between downtime and stale data.
- **Whether upcasters are correct**: If old events have a different schema, the rebuild exercises the entire upcaster chain. If that chain has never been tested end-to-end, the rebuild is the worst time to find out.
- **How to run rebuilds without hurting production**: A rebuild of 500,000 events reads the whole event store and rewrites the projection's table. It runs on the same databases as production traffic.

As a result, projections become as rigid as traditional database tables and schema changes accumulate technical debt. The team can no longer change read models freely, and that capability is what justified event sourcing.

______________________________________________________________________

## The Pattern

Treat projection rebuilds as **standard deployment operations**, not emergency recovery procedures. Plan for them the way you plan for code deployments: test in staging, monitor progress, and have a rollback strategy.

The core principles:

1. **Schema changes to projections should default to rebuild, not migrate.** When a projection's shape changes, deploy the new projector code, then rebuild the projection from events. Reserve `ALTER TABLE` for cases where a rebuild is genuinely impractical (billions of events, hours-long replay).
1. **Test rebuilds in staging first**: A rebuild exercises every upcaster in the chain, every projector handler, and every event version in the event store. Staging catches transformation errors before production.
1. **Use blue-green deployment for zero-downtime rebuilds**: Deploy a new projection class whose database model sets a different `schema_name`, rebuild it in the background, then switch traffic once the rebuild completes.
1. **Monitor rebuild progress**: Use the `RebuildResult` dataclass to track events dispatched, events skipped, and errors. Treat a rebuild with skipped events as a warning that needs investigation.
1. **Run large rebuilds in their own process**: A rebuild reads the event store directly and does not go through the broker, so run it apart from the web workers and the Engine, against a new `schema_name`.

______________________________________________________________________

## Applying the Pattern

[Rebuild a Projection](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md) gives the steps:

- **Schema change:** Add fields to `OrderSummary` and rebuild it in place in [Rebuild after a schema change](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/#rebuild-after-a-schema-change).
- **Live traffic:** Build a second projection beside the live one and switch the readers in [Rebuild without downtime](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/#rebuild-without-downtime).
- **Monitoring:** Read the `RebuildResult` and find the cause of a skipped event in [Check the rebuild result](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/#check-the-rebuild-result).
- **Large rebuilds:** Run the rebuild in its own process in [Keep a large rebuild away from production traffic](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/#keep-a-large-rebuild-away-from-production-traffic).

______________________________________________________________________

## Anti-Patterns

### ALTER TABLE on a projection instead of rebuilding

```
# fragment
# BAD: Treating a projection like a traditional database table
# This bypasses the event-driven architecture entirely.

import sqlalchemy as sa

engine = sa.create_engine("postgresql://localhost/myapp")
with engine.connect() as conn:
    conn.execute(sa.text(
        "ALTER TABLE order_summary ADD COLUMN subtotal FLOAT"
    ))
    conn.execute(sa.text(
        "UPDATE order_summary SET subtotal = total"
    ))
```

This creates several problems:

- The `UPDATE` statement uses guesswork to backfill `subtotal`. The events in the event store contain the actual values. A rebuild would produce correct data.
- The projection's Python class and its database schema are now out of sync. The `OrderSummary` class defines `subtotal` as a field, but the column was added manually rather than through Protean's schema management.
- Future developers will not know whether the projection's data matches the event history. Is the `subtotal` column populated from events, from a one-time migration script, or from a manual `UPDATE`? The provenance is lost.

**Instead:** Update the projection class and projector, then rebuild:

```
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
```

______________________________________________________________________

### Rebuilding in production without testing in staging first

```
# BAD: Rebuilding directly in production without prior validation
ssh production-server
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
```

A rebuild replays every event, starting from the first one in the event store. On the `sql` event store, [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) may have deleted old events, and a rebuild replays only the events left. If you added an event four months ago but never registered an upcaster for its old schema, the rebuild will fail (or worse, silently skip events). If a projector handler has a bug that only manifests with old event data, the rebuild surfaces it in production.

**Instead:** Always rebuild in staging first. Staging should have a representative event store (a snapshot or anonymized copy of production). Verify that `events_skipped == 0` and that the projection data looks correct.

```
# On staging
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
# Verify result, check logs for skipped events, spot-check data

# Only then, on production
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
```

______________________________________________________________________

### Rebuilding without stopping or isolating the projection

```
# fragment
# BAD: Rebuilding a projection that is actively serving queries
# Users see empty or partial results during the rebuild.

domain.init()
with domain.domain_context():
    # This truncates the table first, then replays events.
    # For 30 seconds, the API returns no results.
    domain.rebuild_projection(OrderSummary)
```

`rebuild_projection()` truncates all existing data before replaying events. During the replay, the projection is incomplete. Any API endpoint reading from it will return partial or empty results.

**Instead:** [Rebuild without downtime](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/#rebuild-without-downtime). Deploy a new projection class whose database model sets a different `schema_name`, rebuild in the background, then switch traffic once the rebuild completes.

______________________________________________________________________

### Skipping the rebuild after deploying new projector logic

If you deploy a projector that populates new fields but do not rebuild, only *future* events produce projections with the new fields. Historical records still have the old shape. The read model is inconsistent. Some rows have `subtotal`, `tax`, and `shipping`; others do not.

**Instead:** Always rebuild after deploying projector changes that affect the projection's schema or data mapping.

______________________________________________________________________

## Summary

| Aspect                   | Traditional Migration           | Rebuild Strategy                                 |
| ------------------------ | ------------------------------- | ------------------------------------------------ |
| **Schema change**        | `ALTER TABLE` + backfill script | Update projection class + `rebuild_projection()` |
| **Data correctness**     | Manual backfill logic           | Derived from authoritative event history         |
| **Zero-downtime**        | Complex migration scripts       | Blue-green with `schema_name`                    |
| **Upcaster validation**  | Not exercised                   | Every upcaster is tested end-to-end              |
| **Rollback**             | Reverse migration script        | Redeploy old projection, rebuild again           |
| **Production safety**    | Test migration in staging       | Test rebuild in staging                          |
| **Background execution** | Custom batching logic           | Separate process, server stopped                 |
| **Progress monitoring**  | Custom logging                  | `RebuildResult` stats                            |
| **CLI support**          | Manual scripts                  | `protean projection rebuild`                     |
| **Idempotency**          | Depends on script               | Always, truncate and replay                      |

Projections are derived data. They can always be reconstructed from events. Treat the rebuild as a deployment operation (test it, monitor it, automate it), and you can change a projection's schema without a traditional schema migration.

______________________________________________________________________

Related reading

**Patterns:**

- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Evolve event schemas that projections consume.

**Concepts:**

- [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): What projections are.
- [Projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md): How projectors maintain projections.

**Guides:**

- [Rebuild a Projection](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md): Rebuilding in place, or beside the live projection.
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Defining projections.
- [`protean projection rebuild`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md): CLI command for projection rebuilds.
- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): Transforming old event schemas during replay.
