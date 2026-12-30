from protean import Aggregate, Domain, Event
from protean.fields import auto

# --8<-- [start:granular_events]
customers = Domain(name="Customers")


type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)


class CustomerAddressChanged(Event, part_of=Customer):
    customer_id: CustomerId
    new_street: str
    new_city: str
    new_zip: str


class CustomerPhoneUpdated(Event, part_of=Customer):
    customer_id: CustomerId
    new_phone: str


class CustomerNameCorrected(Event, part_of=Customer):
    customer_id: CustomerId
    new_first_name: str
    new_last_name: str


class CustomerEmailVerified(Event, part_of=Customer):
    customer_id: CustomerId
    verified_email: str


class CustomerTierUpgraded(Event, part_of=Customer):
    customer_id: CustomerId
    new_tier: str


# --8<-- [end:granular_events]

customers.init()
