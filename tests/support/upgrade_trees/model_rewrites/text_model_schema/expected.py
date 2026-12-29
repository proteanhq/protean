# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerMemoryModel(
    DatabaseModel,
    part_of=Customer,
    database_type="memory",
    schema_name="crm_customers",
):
    name = "full_name"


class CustomerSearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="crm_customers",
):
    name = "full_name"


class CustomerFileModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_customers",
):
    name = sa.Column("full_name")
