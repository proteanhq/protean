from decimal import Decimal

from sqlalchemy import Column, String

from protean import Domain

domain = Domain(name="Shop")


@domain.aggregate
class Invoice:
    total: Decimal


@domain.database_model(part_of=Invoice)
class InvoiceModel:
    total = Column(String(collation="PROTEAN_DECIMAL"))
