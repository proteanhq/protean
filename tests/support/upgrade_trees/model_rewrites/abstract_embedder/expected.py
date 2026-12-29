# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, ValueObject

d = Domain()


class Address(ValueObject):
    city: str | None = None


class Party(Aggregate, abstract=True):
    home: Address | None = None


class Customer(Party, Aggregate):
    name: str | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    home_city = sa.Column("town")


class Supplier(Party, Aggregate):
    title: str | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    home_city = sa.Column("town")
