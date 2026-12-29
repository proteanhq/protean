# fmt: off
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    email: str | None = field(max_length=20, default=None)


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX b ON customer (email)"),  # by hand
        Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
    ],
):
    pass


class Supplier(Aggregate):
    email: str | None = field(max_length=20, default=None)


class SupplierSqliteModel(
    DatabaseModel,
    part_of=Supplier,
    database_type="sqlite",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX f ON supplier (email)"),
        Index.from_sql("sqlite", "CREATE INDEX c ON supplier (email)"),
    ],
):
    pass


class Agent(Aggregate):
    email: str | None = field(max_length=20, default=None)


class AgentSqliteModel(
    DatabaseModel,
    part_of=Agent,
    database_type="sqlite",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX d ON agent (email)")],
):
    pass


class Buyer(Aggregate):
    email: str | None = field(max_length=20, default=None)


class BuyerSqliteModel(
    DatabaseModel,
    part_of=Buyer,
    database_type="sqlite",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX e ON buyer (email)")],
):
    pass


class Owner(Aggregate):
    email: str | None = field(max_length=20, default=None)


class OwnerSqliteModel(
    DatabaseModel,
    part_of=Owner,
    database_type="sqlite",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX h ON owner (email)"),
        Index.from_sql("sqlite", "CREATE INDEX g ON owner (email)"),
    ],
):
    pass
