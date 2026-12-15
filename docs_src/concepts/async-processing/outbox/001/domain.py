from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(
    name="Shop",
    config={"server": {"default_subscription_type": "stream"}},
)


class Order(Aggregate):
    order_id: Identifier(identifier=True)
    total: Float(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    total: Float(required=True)


# --8<-- [start:claim]
from datetime import timedelta

from protean.utils.query import F, Q


def claim(dao, message, worker_id, now):
    # Simplified view of the per-message compare-and-swap in the portable claim.
    # A row is eligible when it is pending, failed, or processing under an
    # expired lock, its lock is free, its retry time is due, and it has
    # retries left. The guard also checks the version the worker read, and
    # the claim adds one to it, so an earlier claimant's write, which expects
    # the version its own claim gave the row, is refused.
    eligible = (
        Q(
            id=message.id,
            _version=message._version,
            status__in=["pending", "failed", "processing"],
        )
        & (Q(locked_until__isnull=True) | Q(locked_until__lte=now))
        & (Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now))
        & Q(retry_count__lt=F("max_retries"))
    )
    claimed_count = dao.update_all(
        eligible,
        {
            "status": "processing",
            "locked_by": worker_id,
            "locked_until": now + timedelta(minutes=5),
            "last_processed_at": now,
            "_version": message._version + 1,
        },
    )
    # claimed_count > 0 only for the winning worker
    return claimed_count


# --8<-- [end:claim]

domain.init()
