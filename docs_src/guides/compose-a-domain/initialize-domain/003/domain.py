from protean import Aggregate, Domain, Entity
from protean.fields import String

domain = Domain()


# --8<-- [start:string-reference]
class Account(Entity, part_of="User"):
    email: String(max_length=254)


class User(Aggregate):
    name: String(max_length=50)


# --8<-- [end:string-reference]
