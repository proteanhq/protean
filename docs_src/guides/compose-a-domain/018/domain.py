# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field
from protean.utils.globals import current_domain

domain = Domain()


class User(Aggregate):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None


domain.init()


with domain.domain_context():
    # Access an active, connected instance of User Repository
    user_repo = current_domain.repository_for(User)
# --8<-- [end:full]
