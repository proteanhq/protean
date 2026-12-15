from protean import Domain

fulfillment = Domain(name="Fulfillment")


# --8<-- [start:consumer]
# ── Fulfillment Domain ──────────────────────────────────────────
from protean import Subscriber


class CustomerFactEventSubscriber(Subscriber, stream="customer_fact_events"):
    def __call__(self, payload: dict) -> None:
        # Extracts name, address, tier for shipping decisions
        ...


# --8<-- [end:consumer]

fulfillment.init()
