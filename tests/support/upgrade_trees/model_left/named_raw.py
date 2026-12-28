# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()
RAW = Index.from_sql("sqlite", "CREATE INDEX a ON customer (full_name)")
FIELD = Index.from_sql("sqlite", "CREATE INDEX b ON supplier (name)")
OTHER = Index.from_sql("sqlite", "CREATE INDEX c ON agent (email)")


def build():
    return RAW


class Customer(Aggregate, indexes=[RAW]):
    customer = String(referenced_as="full_name")


class Supplier(Aggregate):
    name = String(referenced_as="supplier_name")


class SupplierSqliteModel(
    DatabaseModel, part_of=Supplier, database_type="sqlite", indexes=[FIELD]
):
    pass


class Agent(Aggregate):
    phone = String(referenced_as="agent_name")


class AgentSqliteModel(
    DatabaseModel, part_of=Agent, database_type="sqlite", indexes=[OTHER]
):
    pass


class Buyer(Aggregate):
    buyer = String(referenced_as="buyer_name")


class BuyerSqliteModel(
    DatabaseModel, part_of=Buyer, database_type="sqlite", indexes=[build()]
):
    pass
