# --8<-- [start:aggregate]
import uuid

from protean import Aggregate, Domain
from protean.fields import Auto, field

domain = Domain(name="Billing")


def invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"


class Invoice(Aggregate):
    invoice_number: Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=invoice_number,
        identity_type="string",
    )
    customer_name: str = field(max_length=100)


# --8<-- [end:aggregate]

domain.init()
