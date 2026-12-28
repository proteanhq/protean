# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate, domain=d):
    name: str | None = None


class CustomerSqliteModel(
    DatabaseModel,
    domain=d,
    part_of=Customer,
    database_type="sqlite",
):
    name = sa.Column("full_name")


class Supplier(Aggregate):
    name: str | None = None


d.register(Supplier)


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    name = sa.Column("company")


d.register(SupplierSqliteModel)


if __name__ == "__main__":
    d.init(traverse=False)
