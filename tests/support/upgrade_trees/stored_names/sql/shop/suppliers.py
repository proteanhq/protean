# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import field


class Address(ValueObject):
    city: str | None = field(max_length=40, default=None)


class Supplier(Aggregate):
    name: str | None = field(max_length=50, default=None)
    shipping_address: Address | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    shipping_address_city = sa.Column("locality")
