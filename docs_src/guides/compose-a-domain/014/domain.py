# --8<-- [start:full]
from protean import Aggregate
from protean.domain import Domain
from protean.fields import Integer, String

domain = Domain()


class User(Aggregate, domain=domain, stream_category="account"):
    first_name: String(max_length=50)
    last_name: String(max_length=50)
    age: Integer()


# --8<-- [end:full]

domain.init()
