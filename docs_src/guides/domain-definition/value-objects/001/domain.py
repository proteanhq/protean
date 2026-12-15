from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Identity")


class Email(ValueObject):
    address: String(max_length=254, required=True)


# --8<-- [start:aggregate]
class User(Aggregate):
    email = ValueObjectField("Email")
    name: String(max_length=30)
    timezone: String(max_length=30)


# --8<-- [end:aggregate]

domain.init()
