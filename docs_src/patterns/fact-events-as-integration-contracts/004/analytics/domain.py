# --8<-- [start:consumer]
# ── Analytics Domain ────────────────────────────────────────────
from protean import Aggregate, Domain, Subscriber
from protean.exceptions import ObjectNotFoundError
from protean.fields import Boolean, Identifier, String

analytics = Domain(name="Analytics")


class CustomerMetrics(Aggregate):
    customer_id: Identifier(required=True)
    tier: String()
    email_domain: String()
    has_phone: Boolean(default=False)
    has_address: Boolean(default=False)


class CustomerAnalyticsSubscriber(Subscriber, stream="customer_fact_events"):
    def __call__(self, payload: dict) -> None:
        data = payload["data"]
        repo = analytics.repository_for(CustomerMetrics)

        try:
            metrics = repo.find_by(customer_id=data["customer_id"])
        except ObjectNotFoundError:
            metrics = CustomerMetrics(customer_id=data["customer_id"])

        # Extracts only the fields Analytics cares about
        metrics.tier = data.get("tier", "STANDARD")
        metrics.email_domain = data["email"].split("@")[-1]
        metrics.has_phone = bool(data.get("phone"))
        metrics.has_address = bool(data.get("shipping_address"))

        repo.add(metrics)


# --8<-- [end:consumer]

analytics.config["message_processing"] = "sync"

analytics.init()
