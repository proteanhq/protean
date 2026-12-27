from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    street = String(max_length=50)


@d.value_object
class Address:  # noqa: F811
    city = String()


@d.aggregate
class Order:
    home = ValueObject(Address)
