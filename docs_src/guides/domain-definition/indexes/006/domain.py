from protean import Domain, Index, Projection
from protean.fields import auto, field

domain = Domain(name="Reporting")


# --8<-- [start:projection]
class OrderSummary(Projection, indexes=[Index("status"), Index("customer_id")]):
    id: str = auto(identifier=True)
    status: str | None = field(max_length=32, default=None)
    customer_id: str | None = field(max_length=64, default=None)


# --8<-- [end:projection]

domain.init()
