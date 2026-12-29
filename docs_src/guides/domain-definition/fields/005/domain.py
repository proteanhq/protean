# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Marketplace")


class Listing(Aggregate):
    # length bounds
    title: str | None = field(max_length=200, min_length=3, default=None)
    # numeric bounds
    priority: int | None = field(min_value=1, max_value=5, default=None)
    discount: float | None = field(min_value=0, max_value=1, default=None)
    # enumerated
    status: str | None = field(choices=["DRAFT", "PUBLISHED", "SOLD"], default=None)


# --8<-- [end:aggregate]

domain.init()
