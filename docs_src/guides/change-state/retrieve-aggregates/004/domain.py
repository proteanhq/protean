from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


# --8<-- [start:limit]
class Person(Aggregate, limit=50):
    # Queries will return at most 50 records by default
    id: int = field(identifier=True)
    name: str = field(max_length=50)


# --8<-- [end:limit]

domain.init()
