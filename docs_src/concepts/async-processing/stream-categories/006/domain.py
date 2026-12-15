from protean import Aggregate, Domain
from protean.fields import Float, String

domain = Domain(name="ecommerce")


# --8<-- [start:event_sourced]
class Account(Aggregate, event_sourced=True):
    account_number: String(required=True)
    balance: Float(default=0.0)


# --8<-- [end:event_sourced]


# --8<-- [start:fact_events]
class User(Aggregate, fact_events=True): ...


# Regular events: ecommerce::user-123
# Fact events: ecommerce::user-fact-123
# --8<-- [end:fact_events]

domain.init()
