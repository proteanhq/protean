# --8<-- [start:setup]
from protean import Aggregate, Domain

domain = Domain(name="Shop")
# --8<-- [end:setup]


# --8<-- [start:before]
# Before (CQRS)
class Order(Aggregate):
    customer_id: str
    status: str = "draft"
    total: float | None = None


# --8<-- [end:before]

domain.init()
