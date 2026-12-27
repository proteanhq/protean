# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Party(Aggregate, abstract=True):
    name: str | None = None


class Customer(Party, Aggregate):
    email: str | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("full_name")


class Supplier(Party, Aggregate):
    email: str | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    name = sa.Column("full_name")


class Agent(Party, Aggregate):
    name: str | None = None
