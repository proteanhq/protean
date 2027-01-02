# --8<-- [start:model]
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
# --8<-- [end:model]


# --8<-- [start:script]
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
# --8<-- [end:script]
