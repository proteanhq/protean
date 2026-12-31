from decimal import Decimal

from protean import Aggregate, Domain, Index
from protean.fields import field
from protean.utils.query import Q

domain = Domain(name="Shop")


class Invoice(
    Aggregate,
    indexes=[
        Index("total"),
        Index("discount", where=Q(total__gt=Decimal("5.5"))),
        Index("total", desc=["total"], name="ix_invoice_total_desc"),
    ],
):
    note: str = field(max_length=100, default="none")
    total: Decimal
    number: Decimal = field(unique=True)
    discount: Decimal | None = field(default=None, precision=30, scale=20)
