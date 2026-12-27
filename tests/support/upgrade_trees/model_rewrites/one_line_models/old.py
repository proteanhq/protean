# isort: skip_file
# fmt: off
from protean import DatabaseModel, Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    name = String(referenced_as="full_name")
    city = String(referenced_as="town")


class CustomerModel(DatabaseModel, part_of=Customer): ...


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"): pass


@d.aggregate
class Supplier:
    name = String(referenced_as="title")


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    pass


@d.aggregate
class Agent:
    name = String(referenced_as="title")


class AgentSqliteModel(DatabaseModel, part_of=Agent, database_type="sqlite"): _label = "x"
