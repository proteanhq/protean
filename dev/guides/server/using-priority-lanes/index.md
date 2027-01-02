# Using Priority Lanes

Here is how to enable priority lanes and route particular workloads through the backfill lane, so they do not interfere with production event processing.

For the conceptual overview (how priority lanes work, ordering guarantees, and when to use them) see [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md).

______________________________________________________________________

## Enable Priority Lanes

Add the `[server.priority_lanes]` section to your domain configuration:

```
# domain.toml
command_processing = "sync"

[outbox]
enabled = true

[server]
default_subscription_type = "stream"

[server.priority_lanes]
enabled = true
threshold = 0              # Priority < 0 goes to backfill
backfill_suffix = "backfill"
```

The command handlers run in the calling process (`command_processing = "sync"`), and the lanes route the events they raise. With `command_processing = "async"`, the engine reads the commands from the broker, and the lanes route the commands too.

The outbox needs a database that outlives the script. The script writes each event and its priority to the outbox, and the Engine publishes the event from another process. An asynchronous command also goes through the outbox when its stream category uses a stream subscription. An in-memory database loses the outbox when the script exits:

- **Events of a state-based aggregate**: The Engine never publishes them.
- **Asynchronous commands in the outbox**: The Engine never receives them.
- **Events of an event-sourced aggregate**: The Engine [rebuilds the missing outbox rows](https://docs.proteanhq.com/dev/guides/server/outbox/#recover-from-a-crash-reconciliation) once, at startup, when the event store outlives the script. A rebuilt row has priority `0`, so with `threshold = 0` the event goes to the primary stream. An event that was already published can be published again.

The startup scan reads the newest 1,000 messages of the event store, and stored commands count toward that limit. It covers only aggregates on the `default` provider. For a larger batch or another provider, move the outbox to a durable database. Then run [`protean outbox reconcile`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) with a `--limit` that covers the batch. Name another provider with `--provider`. Run it before the batch is older than the shorter of `published_retention_hours` and `abandoned_retention_hours` in [`[outbox.cleanup]`](https://docs.proteanhq.com/dev/reference/configuration/#outbox). The startup scan and the command both skip older events, whatever the `--limit`.

[Create the outbox table](https://docs.proteanhq.com/dev/guides/server/outbox/#create-the-outbox-table) in the durable database before you run a batch.

If you use environment overlays, you can enable lanes only in production:

```
# Development: disabled by default
[server.priority_lanes]
enabled = false

# Production: enabled
[production.server.priority_lanes]
enabled = true
threshold = 0
```

After changing the configuration, restart the Engine so it picks up the new settings. You should see log output confirming the backfill consumer group was created:

```
DEBUG: Initialized priority lanes for CustomerProjector:
       primary='crm::customer', backfill='crm::customer:backfill'
```

______________________________________________________________________

## Route Commands to the Backfill Lane

There are two ways to tag commands with a lower priority. Both cause events produced by those commands to be routed to the backfill stream instead of the primary stream.

### Context Manager

Wrap a block of `domain.process()` calls in `processing_priority()`. Every event produced inside the block is tagged with the specified priority:

```
from protean.utils.processing import Priority, processing_priority


type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    loyalty_tier: str = "BRONZE"


class UpdateCustomer(Command, part_of=Customer):
    customer_id: CustomerId = field(identifier=True)
    loyalty_tier: str


records_to_process = [
    {"id": "cust-1", "tier": "GOLD"},
    {"id": "cust-2", "tier": "SILVER"},
]


def backfill_loyalty_tiers():
    with processing_priority(Priority.LOW):
        for record in records_to_process:
            domain.process(
                UpdateCustomer(
                    customer_id=record["id"],
                    loyalty_tier=record["tier"],
                )
            )
```

Use `Priority.LOW` for most batch jobs. Use `Priority.BULK` for the lowest priority work, such as mass imports. A projection rebuild with `domain.rebuild_projection()` reads the event store directly and does not go through the broker, so no priority applies to it.

Contexts can be nested, and the innermost one applies:

```
def process_nested(cmd1, cmd2, cmd3):
    with processing_priority(Priority.LOW):
        domain.process(cmd1)  # LOW

        with processing_priority(Priority.CRITICAL):
            domain.process(cmd2)  # CRITICAL

        domain.process(cmd3)  # LOW again
```

The earlier priority comes back when a context exits, even when the block raises.

### Explicit Parameter

Pass `priority` directly to a single `domain.process()` call:

```
from protean.utils.processing import Priority, processing_priority


type ProductId = str


class Product(Aggregate):
    product_id: ProductId = auto(identifier=True)


class ReindexProduct(Command, part_of=Product):
    product_id: ProductId = field(identifier=True)


def reindex_catalog():
    domain.process(
        ReindexProduct(product_id="SKU-001"),
        priority=Priority.BULK,
    )
```

The explicit parameter takes precedence over any active context manager:

```
def process_urgently(cmd):
    with processing_priority(Priority.LOW):
        # This command uses CRITICAL despite the LOW context
        domain.process(cmd, priority=Priority.CRITICAL)
```

______________________________________________________________________

## Run a Data Migration

### Write the migration script

This script backfills a `loyalty_tier` field on the existing customers. It works on this `Customer` aggregate, and the domain's configuration turns priority lanes on. Your domain also needs the [durable database](#enable-priority-lanes) for its outbox:

```
from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(
    name="CRM",
    config={
        "command_processing": "sync",
        "outbox": {"enabled": True},
        "server": {
            "default_subscription_type": "stream",
            "priority_lanes": {"enabled": True, "threshold": 0},
        },
    },
)


type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str
    lifetime_spend: float = 0.0
    loyalty_tier: str | None = None

    def assign_tier(self, tier: str) -> None:
        self.loyalty_tier = tier
        self.raise_(
            LoyaltyTierAssigned(customer_id=self.customer_id, loyalty_tier=tier)
        )


class LoyaltyTierAssigned(Event, part_of=Customer):
    customer_id: CustomerId
    loyalty_tier: str


class UpdateCustomerTier(Command, part_of=Customer):
    customer_id: CustomerId
    loyalty_tier: str


class CustomerCommandHandler(CommandHandler, part_of=Customer):
    @handle(UpdateCustomerTier)
    def update_tier(self, command: UpdateCustomerTier) -> None:
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.assign_tier(command.loyalty_tier)
        repo.add(customer)


domain.init()
```

The script wraps every `domain.process()` call in `processing_priority(Priority.LOW)`. It reads the customers one page at a time, because a query returns at most 100 records unless you set a limit:

```
"""migrate_loyalty_tiers.py

Backfill loyalty_tier on all existing customers based on their
total lifetime spend. Uses Priority.LOW so that events produced
by this script are routed to the backfill lane.
"""

import logging
import sys
import time

from protean.utils.processing import Priority, processing_priority

logger = logging.getLogger(__name__)

TIER_THRESHOLDS = [
    (10000, "platinum"),
    (5000, "gold"),
    (1000, "silver"),
    (0, "bronze"),
]


def determine_tier(lifetime_spend: float) -> str:
    for threshold, tier in TIER_THRESHOLDS:
        if lifetime_spend >= threshold:
            return tier
    return "bronze"


def customers_in_batches(batch_size: int):
    # A query returns 100 records unless told otherwise, so page through
    # the table instead of reading it with a single `all()`. Production
    # keeps writing while the script runs, so each page starts after the
    # last ID seen. With an offset, deleting a row from an earlier page
    # would shift a later row back past the offset, and it would be skipped.
    query = (
        domain.repository_for(Customer).query.order_by("customer_id").limit(batch_size)
    )
    page = query.all()
    while page.items:
        yield page
        if not page.has_next:
            return
        page = query.filter(customer_id__gt=page.items[-1].customer_id).all()


def run_migration(batch_size: int = 100, dry_run: bool = False):
    with domain.domain_context():
        total = domain.repository_for(Customer).query.all().total
        logger.info(f"Found {total} customers to migrate")

        if dry_run:
            logger.info("Dry run mode -- no changes will be made")
            return

        migrated = 0
        errors = 0
        start_time = time.time()

        # Wrap the entire migration in a LOW priority context.
        # Every command processed inside this block will produce
        # events tagged with priority=-50, routed to backfill.
        with processing_priority(Priority.LOW):
            for page in customers_in_batches(batch_size):
                for customer in page.items:
                    try:
                        tier = determine_tier(customer.lifetime_spend)
                        domain.process(
                            UpdateCustomerTier(
                                customer_id=customer.customer_id,
                                loyalty_tier=tier,
                            )
                        )
                        migrated += 1
                    except Exception as exc:
                        logger.error(
                            f"Failed to migrate customer {customer.customer_id}: {exc}"
                        )
                        errors += 1

                elapsed = time.time() - start_time
                rate = migrated / elapsed if elapsed > 0 else 0
                logger.info(
                    f"Progress: {migrated + errors}/{total} "
                    f"({rate:.0f} records/sec, "
                    f"{migrated} migrated, {errors} errors)"
                )

        elapsed = time.time() - start_time
        logger.info(
            f"Migration complete: {migrated}/{total} migrated, "
            f"{errors} errors, {elapsed:.1f}s elapsed"
        )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    dry_run = "--dry-run" in sys.argv
    run_migration(dry_run=dry_run)
```

Save the script as `migrate_loyalty_tiers.py`. At the top, import `domain`, `Customer` and `UpdateCustomerTier` from the module that defines and initializes your domain. That domain's configuration must name the database that holds your customers and the broker your Engine reads. The example domain above names neither. It starts with an empty in-memory database, so a script that imports it finds no customers.

### Run the script

Do a dry run first. It logs the number of customers and changes nothing:

```
python migrate_loyalty_tiers.py --dry-run
```

Then run the migration while production is running:

```
python migrate_loyalty_tiers.py
```

The script logs the customers it migrated and the errors after each page. It exits with status 0 even when some customers failed, so check the error count in the last line of the log. A second run migrates every customer again and publishes every event again. Check the two streams as the next section shows.

______________________________________________________________________

## Verify That Routing Works

### Check Consumer Group Lag

Stream names are `<domain>::<stream category>`, so the `Customer` stream of the `CRM` domain is `crm::customer`. Watch the consumer groups on both streams:

```
# Primary -- lag should stay near 0
redis-cli XINFO GROUPS crm::customer

# Backfill -- lag grows during the batch, then drains
redis-cli XINFO GROUPS crm::customer:backfill
```

`lag` (Redis 7 and later) is the number of entries the group has not read yet. `pending` is the number it has read but not acknowledged. When both are `0` for every group on the backfill stream, every event published to it has been handled. `XLEN` does not tell you this: it counts every entry still stored in the stream, read or not.

[`protean subscriptions status`](https://docs.proteanhq.com/dev/reference/cli/runtime/subscriptions/index.md) shows the lag of each handler on the primary stream only. The lag in its `OutboxProcessor` row counts the outbox messages with the status `pending` or `processing`.

Zero lag does not mean the batch succeeded. Outbox records may still be waiting to be published (see below). When a handler fails, the subscription retries the message up to its retry limit. When the last retry fails, the subscription moves the message to the dead-letter stream (`crm::customer:backfill:dlq`) and then acknowledges it. Treat the batch as done only when the outbox has no unpublished records and the dead-letter stream holds no batch events.

### Check Outbox Records

Verify that events are tagged with the expected priority:

```
SELECT message_id, priority, stream_name
FROM outbox
ORDER BY created_at DESC
LIMIT 10;
```

Batch events should have a negative priority value (e.g., `-50` for `Priority.LOW`).

### Watch the Observatory

The [Observatory](https://docs.proteanhq.com/dev/reference/server/observability/index.md) shows an `outbox.published` trace for each event as it is published. The `stream` field of the trace holds the stream category (`crm::customer`) for both lanes. Use `XINFO GROUPS` to find the lane an event went to.

______________________________________________________________________

## Troubleshooting

### Events are going to the primary stream instead of backfill

1. Verify `domain.toml` has `[server.priority_lanes] enabled = true`.
1. Verify the Engine was restarted after the config change.
1. Verify the script wraps calls in `with processing_priority(Priority.LOW):`.
1. Verify that the outbox is in a database that outlives the script. After an in-memory outbox is lost, an event that the Engine rebuilds for an event-sourced aggregate goes to the primary stream. [Enable Priority Lanes](#enable-priority-lanes) lists which events it rebuilds.

### Events reach neither stream

1. Verify the Engine is running: `protean server --domain=src/my_domain`.
1. Verify that the outbox is in a database that outlives the script. After an in-memory outbox is lost, the events of a state-based aggregate are never published.
1. For an event-sourced aggregate, move the outbox to a durable database and restart the Engine. The Engine looks for missing outbox rows only at startup.
1. If events are still missing, run `protean outbox reconcile` with a higher `--limit`. The command reads the event store, so it cannot recover events from an event store that was lost too. It also skips events older than the shorter of `published_retention_hours` and `abandoned_retention_hours`, and a higher `--limit` does not change that.

### Backfill stream grows but never drains

1. Verify the Engine is running: `protean server --domain=src/my_domain`.
1. Check that the backfill consumer group exists:

```
redis-cli XINFO GROUPS crm::customer:backfill
```

If no groups are listed, restart the Engine. It creates the backfill consumer group during initialization.

### Deserialization errors on the backfill stream

Events may have been produced by a different version of the domain model. Check the dead letter queue:

```
redis-cli XRANGE crm::customer:backfill:dlq - + COUNT 5
```

If the events have an outdated schema, write an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) to transform them to the current schema.

______________________________________________________________________

## Where to go next

- [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md): How priority lanes work, configuration options, and ordering guarantees.
- [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md): Why a migration needs its own lane, and when it does not.
- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): How the outbox ensures reliable message delivery.
- [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): The Observatory dashboard for monitoring message flow.
