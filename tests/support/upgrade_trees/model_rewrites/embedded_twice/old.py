# isort: skip_file
from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    street = String()
    city = String(referenced_as="town")


@d.aggregate
class Customer:
    shipping_address = ValueObject(Address)


@d.aggregate
class Supplier:
    name = String()
    shipping_address = ValueObject(Address)
