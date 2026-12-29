# fmt: off
from protean import DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()


@d.aggregate(indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)")])
class Customer:
    email = String(max_length=20)


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX b ON customer (email)")  # by hand
    ],
):
    pass


@d.aggregate(indexes=[Index.from_sql("sqlite", "CREATE INDEX c ON supplier (email)")])
class Supplier:
    email = String(max_length=20)


class SupplierSqliteModel(
    DatabaseModel,
    part_of=Supplier,
    database_type="sqlite",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX f ON supplier (email)"),
    ],
):
    pass


@d.aggregate(indexes=[Index.from_sql("sqlite", "CREATE INDEX d ON agent (email)")])
class Agent:
    email = String(max_length=20)


class AgentSqliteModel(
    DatabaseModel, part_of=Agent, database_type="sqlite", indexes=[]
):
    pass


@d.aggregate(indexes=(Index.from_sql("sqlite", "CREATE INDEX e ON buyer (email)"),))
class Buyer:
    email = String(max_length=20)


class BuyerSqliteModel(
    DatabaseModel, part_of=Buyer, database_type="sqlite", indexes=None
):
    pass


@d.aggregate(indexes=[Index.from_sql("sqlite", "CREATE INDEX g ON owner (email)")])
class Owner:
    email = String(max_length=20)


class OwnerSqliteModel(DatabaseModel, part_of=Owner, database_type="sqlite", indexes=[Index.from_sql("sqlite", "CREATE INDEX h ON owner (email)")]):
    pass
