from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

domain = Domain(name="Identity")


# --8<-- [start:class_statement]
class User(Aggregate, domain=domain, limit=50, fact_events=True):
    name = String(required=True)
    addresses = HasMany("Address")


class Address(Entity, part_of=User):
    city = String()


# --8<-- [end:class_statement]
