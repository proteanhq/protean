from decimal import Decimal

from sqlalchemy import Column, String

from protean import Aggregate, DatabaseModel, Domain

domain = Domain(name="Shop")


class Invoice(Aggregate):
    total: Decimal


class InvoiceModel(DatabaseModel, part_of=Invoice):
    total = Column(String(collation="PROTEAN_DECIMAL"))
