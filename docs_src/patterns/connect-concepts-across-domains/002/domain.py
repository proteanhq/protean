# --8<-- [start:sales-customer]
# Sales context: the authority for Customer
from enum import Enum

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

sales = Domain(__file__, "Sales")


class CustomerSegment(Enum):
    STANDARD = "STANDARD"
    PREMIUM = "PREMIUM"


type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str = field(max_length=100)
    email: str
    segment: CustomerSegment = CustomerSegment.STANDARD


# --8<-- [end:sales-customer]


# --8<-- [start:sales-events]
class CustomerRegistered(Event, part_of=Customer):
    customer_id: CustomerId
    name: str
    email: str


class CustomerEmailUpdated(Event, part_of=Customer):
    customer_id: CustomerId
    new_email: str


class CustomerAddressUpdated(Event, part_of=Customer):
    customer_id: CustomerId
    street: str
    city: str
    zip_code: str


class CustomerDeactivated(Event, part_of=Customer):
    customer_id: CustomerId
    reason: str | None = None


# --8<-- [end:sales-events]

sales.init()
