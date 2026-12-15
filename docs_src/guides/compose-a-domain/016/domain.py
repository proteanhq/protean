# --8<-- [start:full]
from protean import Aggregate, Domain, Entity, Event
from protean.fields import Identifier, String

domain = Domain()


class User(Aggregate):
    name: String(max_length=50)


class Credentials(Entity, part_of=User):
    email: String(max_length=254)
    password_hash: String(max_length=128)


class Registered(Event, part_of=User):
    id: Identifier()
    email: String()
    name: String()
    password_hash: String()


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
