import datetime

from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain(name="Authentication")


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


# --8<-- [start:event]
class UserActivated(Event, part_of=User):
    __version__ = 2

    user_id: str
    activated_at: datetime.datetime


# --8<-- [end:event]

domain.init()
