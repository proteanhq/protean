# --8<-- [start:customer]
from protean import Aggregate, Domain, Event, EventHandler, ValueObject, handle
from protean.fields import auto, field

customers = Domain(name="Customers")


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    zip_code: str = field(max_length=20)
    country: str | None = field(max_length=50, default=None)


type CustomerId = str


class Customer(Aggregate, fact_events=True):
    customer_id: CustomerId = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    email: str
    phone: str | None = None
    tier: str = "STANDARD"
    shipping_address: Address | None = None

    def correct_name(self, first_name: str, last_name: str):
        self.first_name = first_name
        self.last_name = last_name
        self.raise_(
            CustomerNameCorrected(
                customer_id=self.customer_id,
                new_first_name=first_name,
                new_last_name=last_name,
            )
        )

    def update_address(self, address: Address):
        self.shipping_address = address
        self.raise_(
            CustomerAddressChanged(
                customer_id=self.customer_id,
                new_street=address.street,
                new_city=address.city,
                new_zip=address.zip_code,
            )
        )

    def upgrade_tier(self, new_tier: str):
        self.tier = new_tier
        self.raise_(
            CustomerTierUpgraded(
                customer_id=self.customer_id,
                new_tier=new_tier,
            )
        )


# --8<-- [end:customer]

customers.config["event_processing"] = "sync"

# --8<-- [start:delta_events]
# Stand-ins for your email provider
notifications: list[tuple[str, dict[str, str]]] = []


def send_address_verification(**details: str) -> None:
    notifications.append(("address_verification", details))


def send_tier_upgrade_notification(**details: str) -> None:
    notifications.append(("tier_upgrade", details))


class CustomerNameCorrected(Event, part_of=Customer):
    customer_id: CustomerId
    new_first_name: str
    new_last_name: str


class CustomerAddressChanged(Event, part_of=Customer):
    customer_id: CustomerId
    new_street: str
    new_city: str
    new_zip: str


class CustomerTierUpgraded(Event, part_of=Customer):
    customer_id: CustomerId
    new_tier: str


class CustomerNotificationHandler(EventHandler, part_of=Customer):
    @handle(CustomerAddressChanged)
    def on_address_changed(self, event: CustomerAddressChanged):
        # Send address verification email -- only triggers on address changes
        send_address_verification(
            customer_id=event.customer_id,
            new_city=event.new_city,
            new_zip=event.new_zip,
        )

    @handle(CustomerTierUpgraded)
    def on_tier_upgraded(self, event: CustomerTierUpgraded):
        # Send congratulations -- only triggers on tier changes
        send_tier_upgrade_notification(
            customer_id=event.customer_id,
            new_tier=event.new_tier,
        )


# --8<-- [end:delta_events]

customers.init()
