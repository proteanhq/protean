# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate, schema_name="customers"):
    customer = String(referenced_as="customer_name")


class Supplier(Aggregate):
    supplier = String(referenced_as="supplier_name")


class Agent(Aggregate):
    agent = String(referenced_as="agent_name")


class Free(Aggregate):
    free = String(referenced_as="free_name")


Buyer = Customer
OPTIONS = {"part_of": Agent, "schema_name": "agents"}


def seller():
    return Supplier


class BuyerModel(DatabaseModel, part_of=Buyer, schema_name="buyers"):
    pass


class SellerModel(DatabaseModel, part_of=seller()):
    pass


class AgentModel(DatabaseModel, **OPTIONS):
    pass
