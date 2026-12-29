from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="People")


# --8<-- [start:aggregate]
class Person(Aggregate):
    name: String(required=True, referenced_as="full_name")
    email: str | None = None


# --8<-- [end:aggregate]

domain.init()
