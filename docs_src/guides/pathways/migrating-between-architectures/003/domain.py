# --8<-- [start:setup]
from protean import Aggregate, Domain
from protean.fields import Float, Identifier, String

domain = Domain(name="Shop")
# --8<-- [end:setup]


# --8<-- [start:before]
# Before (CQRS)
class Order(Aggregate):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()


# --8<-- [end:before]

domain.init()
