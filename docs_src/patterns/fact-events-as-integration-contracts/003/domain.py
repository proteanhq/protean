# --8<-- [start:subscriber]
from protean import Aggregate, Domain, Subscriber
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto

fulfillment = Domain(name="Fulfillment")


class ShippingProfile(Aggregate):
    """Fulfillment domain's local model of a customer."""

    profile_id: str = auto(identifier=True)
    customer_id: str
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    street: str | None = None
    city: str | None = None
    zip_code: str | None = None
    tier: str = "STANDARD"


class CustomerFactEventSubscriber(Subscriber, stream="customer_fact_events"):
    def __call__(self, payload: dict) -> None:
        # Protean publishes the event fields under "data", beside "metadata"
        data = payload["data"]
        repo = fulfillment.repository_for(ShippingProfile)

        try:
            profile = repo.find_by(customer_id=data["customer_id"])
        except ObjectNotFoundError:
            profile = ShippingProfile(customer_id=data["customer_id"])

        # Overwrite everything from the latest snapshot
        address = data.get("shipping_address") or {}
        profile.full_name = f"{data['first_name']} {data['last_name']}"
        profile.email = data["email"]
        profile.phone = data.get("phone") or ""
        profile.street = address.get("street", "")
        profile.city = address.get("city", "")
        profile.zip_code = address.get("zip_code", "")
        profile.tier = data.get("tier", "STANDARD")

        repo.add(profile)


# --8<-- [end:subscriber]

fulfillment.config["message_processing"] = "sync"

fulfillment.init()
