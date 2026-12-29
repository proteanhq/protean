from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


# --8<-- [start:string-reference]
class Account(Entity, part_of="User"):
    email: str | None = field(max_length=254, default=None)


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


# --8<-- [end:string-reference]
