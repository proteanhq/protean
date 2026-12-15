from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


# --8<-- [start:limit]
class Person(Aggregate, limit=50):
    # Queries will return at most 50 records by default
    id: Integer(identifier=True)
    name: String(required=True, max_length=50)


# --8<-- [end:limit]

domain.init()
