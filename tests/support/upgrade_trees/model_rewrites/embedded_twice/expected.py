# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, ValueObject

d = Domain()


class Address(ValueObject):
    street: str | None = None
    city: str | None = None


class Customer(Aggregate):
    shipping_address: Address | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    shipping_address_city = sa.Column("town")


class Supplier(Aggregate):
    name: str | None = None
    shipping_address: Address | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    shipping_address_city = sa.Column("town")
