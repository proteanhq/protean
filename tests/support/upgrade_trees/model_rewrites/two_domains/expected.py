# isort: skip_file
# fmt: off
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

first = Domain(name="first")
second = Domain(name="second")


class Customer(Aggregate, domain=first):
    name: str | None = field(max_length=50, default=None)


class CustomerSqliteModel(
    DatabaseModel,
    domain=first,
    part_of=Customer,
    database_type="sqlite",
):
    name = sa.Column("full_name")


class Supplier(Aggregate, domain=second):
    name: str | None = field(max_length=50, default=None)


class SupplierSqliteModel(
    DatabaseModel,
    domain=second,
    part_of=Supplier,
    database_type="sqlite",
):
    name = sa.Column("company")


def build():
    local = Domain(name="local")

    class Agent(Aggregate):
        name: str | None = field(max_length=50, default=None)

    local.register(Agent)

    class AgentSqliteModel(DatabaseModel, part_of=Agent, database_type="sqlite"):
        name = sa.Column("label")

    local.register(AgentSqliteModel)

    local.init(traverse=False)
    return local


first.init(traverse=False)
second.init(traverse=False)
