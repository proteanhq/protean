# --8<-- [start:aggregate]
from protean import Aggregate, Domain

domain = Domain(name="People", config={"identity_type": "uuid"})


class Person(Aggregate):
    name: str


# --8<-- [end:aggregate]

domain.init()
