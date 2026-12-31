from decimal import Decimal

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Invoice(Aggregate):
    note: str = field(max_length=50, default="none")
    total: Decimal
    number: Decimal = field(unique=True)
    fee: Decimal | None = field(default=None, precision=19, scale=4)
