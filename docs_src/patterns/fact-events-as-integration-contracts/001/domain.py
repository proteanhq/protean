from protean import Aggregate, Domain, Event
from protean.fields import Auto, Identifier, String

# --8<-- [start:granular_events]
customers = Domain(name="Customers")


class Customer(Aggregate):
    customer_id: Auto(identifier=True)


class CustomerAddressChanged(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    new_street: String(required=True)
    new_city: String(required=True)
    new_zip: String(required=True)


class CustomerPhoneUpdated(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    new_phone: String(required=True)


class CustomerNameCorrected(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    new_first_name: String(required=True)
    new_last_name: String(required=True)


class CustomerEmailVerified(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    verified_email: String(required=True)


class CustomerTierUpgraded(Event, part_of=Customer):
    customer_id: Identifier(required=True)
    new_tier: String(required=True)


# --8<-- [end:granular_events]

customers.init()
