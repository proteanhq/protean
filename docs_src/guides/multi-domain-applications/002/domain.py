from protean import Aggregate, Domain

identity_domain = Domain(name="Identity")


# --8<-- [start:fact-events]


class Customer(Aggregate, fact_events=True):
    name: str
    email: str
    segment: str | None = None


# --8<-- [end:fact-events]

identity_domain.init()
