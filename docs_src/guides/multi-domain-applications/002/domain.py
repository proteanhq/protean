from protean import Aggregate, Domain

identity_domain = Domain(name="Identity")


# --8<-- [start:fact-events]
from protean.fields import String


class Customer(Aggregate, fact_events=True):
    name = String(required=True)
    email = String(required=True)
    segment = String()


# --8<-- [end:fact-events]

identity_domain.init()
