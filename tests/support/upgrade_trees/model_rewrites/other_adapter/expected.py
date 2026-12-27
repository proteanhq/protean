# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("full_name")


class CustomerWarehouseModel(
    DatabaseModel, part_of=Customer, database_type="postgresql"
):
    name = sa.Column("full_name")
