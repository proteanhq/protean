from decimal import Decimal

from protean import Domain
from protean.fields import field

domain = Domain(name="Shop")


@domain.aggregate
class Invoice:
    note: str = field(max_length=50, default="none")
    total: Decimal
    tax: Decimal | None = None
    number: Decimal = field(unique=True)
