from protean import Aggregate, Domain
from protean.fields import Float, Identifier, String

domain = Domain(name="Shop")


# --8<-- [start:after]
# After (Event Sourcing)
class Order(Aggregate, event_sourced=True):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()


# --8<-- [end:after]

domain.init()
