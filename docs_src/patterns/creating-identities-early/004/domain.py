from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="CreatingIdentitiesEarlyBooks")


# --8<-- [start:natural-key]
class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)
    title: str = field(max_length=200)


# --8<-- [end:natural-key]

domain.init()
