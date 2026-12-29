# isort: skip_file
from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="town")


@d.aggregate(abstract=True)
class Party:
    home = ValueObject(Address)


@d.aggregate
class Customer(Party):
    name = String()


@d.aggregate
class Supplier(Party):
    title = String()
