from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="home_city")


@d.aggregate
class Customer:
    home = ValueObject(Address)
    work = ValueObject(Address)


@d.aggregate
class Buyer:
    name = String(referenced_as="full_name")


@d.aggregate(schema_name="buyers")
class BuyerSqlite:
    label = String()
