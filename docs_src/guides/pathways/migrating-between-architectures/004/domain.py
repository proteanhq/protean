from protean import Aggregate, Domain

domain = Domain(name="Shop")


# --8<-- [start:after]
# After (Event Sourcing)
class Order(Aggregate, event_sourced=True):
    customer_id: str
    status: str = "draft"
    total: float | None = None


# --8<-- [end:after]

domain.init()
