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

### Simple rebuild after a schema change

The most common scenario: you add, rename, or remove fields on a projection. Deploy the updated projector, then rebuild.

The examples use this `Order` aggregate. Its `OrderPlaced` event already carries the subtotal, tax, and shipping:

```
from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=100)
    subtotal: float = 0.0
    tax: float = 0.0
    shipping: float = 0.0
    status: str = field(max_length=20, default="draft")

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_name=self.customer_name,
                subtotal=self.subtotal,
                tax=self.tax,
                shipping=self.shipping,
            )
        )

    def ship(self) -> None:
        self.status = "shipped"
        self.raise_(OrderShipped(order_id=self.order_id))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
```

**Before**, original projection:

```
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)
```

**After**: the updated projection, with the total decomposed:

```
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None
    total: float | None = None
    status: str | None = field(max_length=20, default=None)
```

The projector is updated to populate the new fields:

```
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
        repo.add(
            OrderSummary(
                order_id=event.order_id,
                customer_name=event.customer_name,
                subtotal=event.subtotal,
                tax=event.tax,
                shipping=event.shipping,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )
```

Deploy the code, then rebuild:

```
# CLI: rebuild a specific projection
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
```

Or from within a script:

```
def rebuild_order_summary():
    with domain.domain_context():
        result = domain.rebuild_projection(OrderSummary)

        print(f"Events dispatched: {result.events_dispatched}")
        print(f"Events skipped:    {result.events_skipped}")
        print(f"Errors:            {result.errors}")
        print(f"Success:           {result.success}")
    return result
```

Rebuild is idempotent

`rebuild_projection()` truncates existing data before replaying. Running it twice produces the same result. There is no need to "undo" a failed rebuild. Fix the cause and rebuild again.

______________________________________________________________________

### Blue-green deployment for zero-downtime rebuilds

For projections that serve live traffic (e.g. an API endpoint backed by `OrderSummary`), you cannot truncate and rebuild in place without a period where the projection is empty or incomplete. Blue-green deployment solves this.

**Step 1: Deploy a new projection class with a different table name.**

Keep the old `OrderSummary` running. Deploy a new class alongside it. Its database model sets `schema_name`, which names the new table:

```
# The existing projection -- still serving traffic
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


# The new projection. Its database model names a new table for the same data.
class OrderSummaryV2(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


class OrderSummaryV2Model(
    DatabaseModel, part_of=OrderSummaryV2, schema_name="order_summary_v2"
):
    pass
```

**Step 2: Deploy a projector for the new projection.**

```
class OrderSummaryV2Projector(
    Projector,
    projector_for=OrderSummaryV2,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummaryV2)
        # A rebuild may already hold this row: the new projector's first Engine
        # run starts at the beginning of the event store and replays it
        try:
            repo.get(event.order_id)
            return
        except ObjectNotFoundError:
            pass
        repo.add(
            OrderSummaryV2(
                order_id=event.order_id,
                customer_name=event.customer_name,
                subtotal=event.subtotal,
                tax=event.tax,
                shipping=event.shipping,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderSummaryV2)
        summary = repo.get(event.order_id)
        summary.status = "shipped"
        repo.add(summary)
```

**Step 3: Rebuild the new projection in the background.**

```
def rebuild_v2():
    with domain.domain_context():
        result = domain.rebuild_projection(OrderSummaryV2)

        if result.success:
            print(
                f"OrderSummaryV2 rebuilt: {result.events_dispatched} events processed"
            )
        else:
            print(f"Rebuild failed: {result.errors}")
    return result
```

During the rebuild, the old `OrderSummary` continues serving traffic. The new `order_summary_v2` table fills from the event store.

A rebuild empties the projection's table, reads the events, and then replays them. The Engine may write a row for the same projection during the rebuild, from an event the rebuild did not read. The rebuild can then erase that row. That is why `protean projection rebuild` asks you to stop the server first. Stop the Engine for the rebuild, or rebuild before the Engine starts with the new projector. Reads do not go through the Engine, so the old projection keeps answering queries. Its updates wait until the Engine starts again.

A rebuild does not move the new projector's subscription position. When the Engine first runs the new projector, it starts at the beginning of the event store and delivers the events the rebuild already replayed. That is why the `OrderPlaced` handler in Step 2 skips an order whose row already exists. A handler that inserts without that check fails on the second delivery with a uniqueness error.

**Step 4: Switch traffic.**

Once the rebuild completes and you have verified the data, update the API or query layer to read from `OrderSummaryV2` instead of `OrderSummary`. This can be a feature flag, a configuration change, or a code deployment.

```
from fastapi import FastAPI

app = FastAPI()


# Before: reading from the old projection
@app.get("/orders/{order_id}/summary")
def get_order_summary(order_id: str):
    return domain.view_for(OrderSummary).get(order_id).to_dict()


app = FastAPI()


# After: reading from the new projection
@app.get("/orders/{order_id}/summary")
def get_order_summary_v2(order_id: str):
    return domain.view_for(OrderSummaryV2).get(order_id).to_dict()
```

**Step 5: Clean up.**

After you confirm the switch is stable, remove the old `OrderSummary` class and its projector. Then drop the `order_summary` table. Optionally rename `OrderSummaryV2` to `OrderSummary`. Keep `schema_name="order_summary_v2"` on its database model to preserve the table name.

Keep both projectors running during the transition

While both projections are live, both projectors must be processing events. Once the rebuild finishes and the Engine runs again, new events must be applied to both the old and new projections. The Engine handles this automatically since both projectors are registered in the domain.

______________________________________________________________________

### Monitoring rebuild progress with RebuildResult

The `RebuildResult` dataclass provides all the information you need to assess a rebuild:

```
from protean.utils.projection_rebuilder import RebuildResult


def rebuild_and_report() -> RebuildResult:
    with domain.domain_context():
        result: RebuildResult = domain.rebuild_projection(OrderSummaryV2)

        # Basic outcome
        print(f"Projection:   {result.projection_name}")
        print(f"Success:      {result.success}")

        # Volume stats
        print(f"Dispatched:   {result.events_dispatched}")
        print(f"Skipped:      {result.events_skipped}")

        # Infrastructure stats
        print(f"Projectors:   {result.projectors_processed}")
        print(f"Categories:   {result.categories_processed}")

        # Errors (empty list on success)
        if result.errors:
            for error in result.errors:
                print(f"  ERROR: {error}")
    return result
```

`events_skipped` is the critical metric. A skipped event means either:

- The event type could not be resolved (a deprecated event without an upcaster chain). This is expected if you have retired old event types.
- A projector handler raised an exception. This usually indicates a bug in the projector or an upcaster.

Log skipped events

The `rebuild_projection()` function logs each skipped event at `WARNING` level with the event type and global position. Review these logs after every rebuild to ensure no important events were silently dropped.

______________________________________________________________________

### Keeping a large rebuild away from production traffic

A rebuild does not go through the broker. `rebuild_projection()` reads events from the event store and calls the projector's handlers in the same process. It writes no outbox rows and publishes nothing to a broker stream, so it never sits in the queue ahead of production events. For the same reason, `processing_priority()` and priority lanes have no effect on a rebuild.

The load a large rebuild adds falls on the event store and on the projection's database. To keep it away from production:

- Run the rebuild in its own process, with `protean projection rebuild` or a script like the one above. Do not run it in a web worker.
- Rebuild into a new `schema_name` with the blue-green steps above, so readers never see a half-built table.
- Use `batch_size` to set how many events each round trip to the event store reads: `domain.rebuild_projection(OrderSummaryV2, batch_size=200)`. It does not lower the total. The rebuild still reads every event in the projector's stream categories and holds them in memory before it replays them.

Priority lanes help when a backfill sends commands through `domain.process()`, because those commands raise events that go through the outbox and the broker. See [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md).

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

**Instead:** Use the blue-green deployment pattern described above. Deploy a new projection class whose database model sets a different `schema_name`, rebuild in the background, then switch traffic once the rebuild completes.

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

- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Defining projections.
- [`protean projection rebuild`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md): CLI command for projection rebuilds.
- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): Transforming old event schemas during replay.
