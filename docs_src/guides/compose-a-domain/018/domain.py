# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Integer, String
from protean.utils.globals import current_domain

domain = Domain()


class User(Aggregate):
    first_name: String(max_length=50)
    last_name: String(max_length=50)
    age: Integer()


domain.init()


with domain.domain_context():
    # Access an active, connected instance of User Repository
    user_repo = current_domain.repository_for(User)
# --8<-- [end:full]
