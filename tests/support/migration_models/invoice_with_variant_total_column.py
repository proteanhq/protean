from decimal import Decimal

from sqlalchemy import Column, Numeric, String

from protean import Domain

domain = Domain(name="Shop")


@domain.aggregate
class Invoice:
    total: Decimal


@domain.database_model(part_of=Invoice)
class InvoiceModel:
    total = Column(
        Numeric(10, 2).with_variant(String(collation="protean_decimal"), "sqlite")
    )
