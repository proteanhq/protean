# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (full_name)")],
):
    name = sa.Column("full_name")


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX a ON customer (full_name)"),
        Index.from_sql("postgresql", "CREATE INDEX b ON customer (full_name)"),
    ],
):
    pass


class Supplier(Aggregate):
    name: str | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    name = sa.Column("company")


class SupplierModel(DatabaseModel, part_of=Supplier, indexes=None):
    pass
