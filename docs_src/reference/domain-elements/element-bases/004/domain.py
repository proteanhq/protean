from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Identity")


# --8<-- [start:class_statement]
class User(Aggregate, limit=50, fact_events=True):
    name: str
    addresses: list["Address"] = field(default_factory=list)


class Address(Entity, part_of=User):
    city: str | None = None


# --8<-- [end:class_statement]

domain.init()
