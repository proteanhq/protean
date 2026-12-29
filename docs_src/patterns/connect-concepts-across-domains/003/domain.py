from enum import Enum

from protean import Aggregate, Domain
from protean.fields import auto, field

sales = Domain(__file__, "Sales")


class CustomerSegment(Enum):
    STANDARD = "STANDARD"
    PREMIUM = "PREMIUM"


# --8<-- [start:fact-events]
# Sales context: enable fact events
class Customer(Aggregate, fact_events=True):
    customer_id: str = auto(identifier=True)
    name: str = field(max_length=100)
    email: str
    segment: CustomerSegment = CustomerSegment.STANDARD


# --8<-- [end:fact-events]

sales.init()
