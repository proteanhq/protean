from protean import Aggregate, Domain, Event
from protean.fields import DateTime, Identifier, String

domain = Domain(name="Authentication")


class User(Aggregate):
    name: String(max_length=50)


# --8<-- [start:event]
class UserActivated(Event, part_of=User):
    __version__ = 2

    user_id: Identifier(required=True)
    activated_at: DateTime(required=True)


# --8<-- [end:event]

domain.init()
