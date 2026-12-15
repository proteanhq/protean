from enum import Enum

from protean import Aggregate, Domain
from protean.fields import Auto, String

sales = Domain(__file__, "Sales")


class CustomerSegment(Enum):
    STANDARD = "STANDARD"
    PREMIUM = "PREMIUM"


# --8<-- [start:fact-events]
# Sales context: enable fact events
class Customer(Aggregate, fact_events=True):
    customer_id: Auto(identifier=True)
    name: String(required=True, max_length=100)
    email: String(required=True)
    segment: String(choices=CustomerSegment, default="STANDARD")


# --8<-- [end:fact-events]

sales.init()
