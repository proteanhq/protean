# Rebuild a Projection

CQRS ES

A rebuild empties a projection and replays the stored events through its projectors. Run one after you change a projection's fields or its projector. See [Treat Projection Rebuilds as a Deployment Strategy](https://docs.proteanhq.com/dev/patterns/projection-rebuilds-as-deployment/index.md) for the reasons to rebuild a projection and to test the rebuild in staging.

______________________________________________________________________

## Rebuild after a schema change

When you add, rename, or remove fields on a projection, deploy the updated projector and then rebuild.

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

The original projection holds only the total:

```
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)
```

Add the new fields to the projection:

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

Update the projector to populate them:

```
from protean.exceptions import ObjectNotFoundError


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
        # A rebuild may already hold this row: the server also delivers the
        # events that were written while it was stopped
        try:
            repo.get(event.order_id)
            return
        except ObjectNotFoundError:
            pass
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

A rebuild replaces rows and never changes the table. On a SQL database, write a migration on the dev box and commit it with the code:

```
protean db migrate --domain=my_app.ordering -m "change order summary"
```

See [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md) to create the migrations folder and review the migration. Before you rename or remove a field, read [Keep the schema compatible with the running code](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#keep-the-schema-compatible-with-the-running-code).

Stop the server and deploy the code. Then apply the migration:

```
protean db upgrade --domain=my_app.ordering
```

Apply the migration before the rebuild

Without the new columns, the rebuild empties the projection and skips every event. `protean projection rebuild` still exits with code 0.

Rebuild the projection from the command line:

```
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
```

Or rebuild it from a script:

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

When the rebuild finishes, start the server. The server delivers the events that were written while it was stopped, and the rebuild has already replayed them. That is why the `OrderPlaced` handler skips an order whose row already exists. A second insert would fail with a uniqueness error.

Rebuild is idempotent

`rebuild_projection()` truncates existing data before replaying. Running it twice produces the same result. There is no need to "undo" a failed rebuild. Fix the cause and rebuild again.

______________________________________________________________________

## Rebuild without downtime

A rebuild in place leaves the projection empty or incomplete until it finishes. For a projection that serves live traffic, such as an API endpoint backed by `OrderSummary`, build a second projection beside it and then switch the readers. This is a blue-green deployment.

### Deploy a new projection class with a different table name

Keep the old `OrderSummary` running. Deploy a new class alongside it. Its database model sets `schema_name`, which names the new table:

```
from protean import DatabaseModel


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

The rebuild needs the `order_summary_v2` table. On a SQL database, write and apply a migration with the two `protean db` commands from [Rebuild after a schema change](#rebuild-after-a-schema-change). The migration creates the new table and leaves `order_summary` unchanged.

### Deploy a projector for the new projection

```
from protean.exceptions import ObjectNotFoundError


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

A rebuild does not move the new projector's subscription position. When the Engine first runs the new projector, it starts at the beginning of the event store and delivers the events the rebuild already replayed. That is why the `OrderPlaced` handler skips an order whose row already exists. A handler that inserts without that check fails on the second delivery with a uniqueness error.

Keep both projectors running during the transition

While both projections are live, both projectors must be processing events. Once the rebuild finishes and the Engine runs again, new events must be applied to both the old and new projections. The Engine handles this automatically since both projectors are registered in the domain.

### Rebuild the new projection in the background

Once the new table exists, stop the Engine for the rebuild, or rebuild before the Engine starts with the new projector:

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

A rebuild empties the projection's table, reads the events, and then replays them. The Engine may write a row for the same projection during the rebuild, from an event the rebuild did not read. The rebuild can then erase that row. That is why `protean projection rebuild` asks you to stop the server first. Reads do not go through the Engine, so the old projection keeps answering queries. Its updates wait until you start the Engine after the rebuild.

### Switch the traffic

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

### Remove the old projection

After you confirm the switch is stable, remove the old `OrderSummary` class and its projector. Then drop the `order_summary` table. Optionally rename `OrderSummaryV2` to `OrderSummary`. Keep `schema_name="order_summary_v2"` on its database model to preserve the table name.

______________________________________________________________________

## Check the rebuild result

`rebuild_projection()` returns a `RebuildResult`, which reports what the rebuild processed:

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

Check `events_skipped` first. The rebuild skips an event in two cases:

- **Failed conversion:** The rebuild cannot turn the stored message into an event. The type may no longer be registered, the stored payload may not fit the current fields, or an upcaster may have raised an exception. Expect this case for an event type you removed without an upcaster.
- **Failed handler:** A projector handler raised an exception. The usual cause is a bug in the projector.

Log skipped events

`rebuild_projection()` logs each skipped event with its global position. It logs a failed conversion at `ERROR` level, with the traceback. A failed handler gets the same record, unless the handler raised `ConfigurationError`. The rebuild logs that error at `WARNING` level, with the event type. Review these logs after every rebuild.

______________________________________________________________________

## Keep a large rebuild away from production traffic

A rebuild does not go through the broker. `rebuild_projection()` reads events from the event store and calls the projector's handlers in the same process. It writes no outbox rows and publishes nothing to a broker stream, so it never sits in the queue ahead of production events. For the same reason, `processing_priority()` and priority lanes have no effect on a rebuild.

The load a large rebuild adds falls on the event store and on the projection's database. To keep it away from production:

- **Use a separate process:** Run `protean projection rebuild` or a script like the ones above in its own process. Do not run it in a web worker.
- **Use a new table:** Rebuild into a new `schema_name` with the steps in [Rebuild without downtime](#rebuild-without-downtime), so readers never see a half-built table.
- **Set the batch size:** Use `batch_size` to set how many events each round trip to the event store reads: `domain.rebuild_projection(OrderSummaryV2, batch_size=200)`. It does not lower the total. The rebuild still reads every event in the projector's stream categories and holds them in memory before it replays them.

Priority lanes help when a backfill sends commands through `domain.process()`, because those commands raise events that go through the outbox and the broker. See [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md).
