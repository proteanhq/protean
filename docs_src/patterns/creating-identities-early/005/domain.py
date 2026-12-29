# --8<-- [start:sequence]
import itertools

from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="CreatingIdentitiesEarlyInvoices")

_invoice_numbers = itertools.count(1)


def next_invoice_number() -> int:
    return next(_invoice_numbers)


class Invoice(Aggregate):
    invoice_id: str = auto(identifier=True)
    invoice_number: int = field(default_factory=next_invoice_number, unique=True)
    # ...
    # --8<-- [end:sequence]
    customer_name: str | None = field(max_length=100, default=None)


domain.init()
