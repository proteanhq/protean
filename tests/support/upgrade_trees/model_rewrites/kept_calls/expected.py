# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_customers",
):
    name = sa.Column("full_name")


def other():
    second = Domain()
    second.register(Customer)
    second.register(CustomerModel)
    second.register(CustomerSqliteModel)
    return second
