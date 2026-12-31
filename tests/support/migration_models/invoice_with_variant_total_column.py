from decimal import Decimal

from sqlalchemy import Column, Numeric, String

from protean import Aggregate, DatabaseModel, Domain

domain = Domain(name="Shop")


class Invoice(Aggregate):
    total: Decimal


class InvoiceModel(DatabaseModel, part_of=Invoice):
    total = Column(
        Numeric(10, 2).with_variant(String(collation="protean_decimal"), "sqlite")
    )
