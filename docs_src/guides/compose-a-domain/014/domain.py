# --8<-- [start:full]
from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()


class User(Aggregate, domain=domain, stream_category="account"):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None


# --8<-- [end:full]

domain.init()
