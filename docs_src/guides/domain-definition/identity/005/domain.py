# --8<-- [start:aggregate]
import uuid

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Billing")


def invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"


class Invoice(Aggregate):
    invoice_number: str = field(
        identifier=True, max_length=16, default_factory=invoice_number
    )
    customer_name: str = field(max_length=100)


# --8<-- [end:aggregate]

domain.init()
