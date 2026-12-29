from protean import Aggregate, Domain, Entity
from protean.fields import HasMany

domain = Domain(name="Identity")


# --8<-- [start:class_statement]
class User(Aggregate, limit=50, fact_events=True):
    name: str
    addresses = HasMany("Address")


class Address(Entity, part_of=User):
    city: str | None = None


# --8<-- [end:class_statement]

domain.init()
