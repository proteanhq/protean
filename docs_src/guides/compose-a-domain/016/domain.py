# --8<-- [start:full]
from protean import Aggregate, Domain, Entity, Event
from protean.fields import field

domain = Domain()


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Credentials(Entity, part_of=User):
    email: str | None = field(max_length=254, default=None)
    password_hash: str | None = field(max_length=128, default=None)


class Registered(Event, part_of=User):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


domain.init()

print(domain.registry.elements)
""" Output:
{
    'aggregates': [<class '__main__.User'>],
    'events': [<class '__main__.Registered'>],
    'entities': [<class '__main__.Credentials'>]
}
"""
# --8<-- [end:full]
