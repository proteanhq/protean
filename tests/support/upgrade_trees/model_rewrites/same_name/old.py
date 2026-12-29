from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="home_city")


@d.aggregate
class Customer:
    name = String(referenced_as="name")
    home = ValueObject(Address)
