from decimal import Decimal

from sqlalchemy import Column, Numeric, String

from protean import Domain, Index
from protean.utils.query import Q

domain = Domain(name="Shop")


@domain.aggregate(indexes=[Index("total", where=Q(total__gt="5.5"))])
class Invoice:
    total: Decimal


@domain.database_model(part_of=Invoice)
class InvoiceModel:
    total = Column(
        Numeric(10, 2).with_variant(String(collation="protean_decimal"), "sqlite")
    )
