# isort: skip_file
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate(abstract=True)
class Party:
    name = String(referenced_as="full_name")


@d.aggregate
class Customer(Party):
    email = String()


@d.aggregate
class Supplier(Party):
    email = String()


@d.aggregate
class Agent(Party):
    name = String()
