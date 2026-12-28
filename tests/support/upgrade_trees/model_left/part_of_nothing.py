# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate):
    customer = String(referenced_as="customer_name")


class AnyModel(DatabaseModel, part_of=globals()["Customer"]):
    pass
