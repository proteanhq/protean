# isort: skip_file
# fmt: off
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    name: str | None = None
    city: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"): ...


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_customers",
):
    name = sa.Column("full_name")
    city = sa.Column("town")


class Supplier(Aggregate):
    name: str | None = None


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    name = sa.Column("title")


class Agent(Aggregate):
    name: str | None = None


class AgentSqliteModel(DatabaseModel, part_of=Agent, database_type="sqlite"):
    _label = "x"
    name = sa.Column("title")
