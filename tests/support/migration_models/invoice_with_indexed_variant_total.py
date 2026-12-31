from decimal import Decimal

from sqlalchemy import Column, Numeric, String

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.utils.query import Q

domain = Domain(name="Shop")


class Invoice(Aggregate, indexes=[Index("total", where=Q(total__gt="5.5"))]):
    total: Decimal


class InvoiceModel(DatabaseModel, part_of=Invoice):
    total = Column(
        Numeric(10, 2).with_variant(String(collation="protean_decimal"), "sqlite")
    )
