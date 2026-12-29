# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="legacy_customers",
):
    name = sa.Column("full_name")


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="legacy_customers"):
    pass
