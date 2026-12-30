# --8<-- [start:choices]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="ReferenceDataChoices")


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    status: str = field(
        choices=["draft", "placed", "shipped", "delivered"], default="draft"
    )


# --8<-- [end:choices]

domain.init()
