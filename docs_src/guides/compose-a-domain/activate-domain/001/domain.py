from protean import Aggregate, Domain, current_domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)


domain.init()

# --8<-- [start:manual]
context = domain.domain_context()

# Activate the domain
context.push()

# Do something interesting
user_repo = current_domain.repository_for(User)

# Reset domain stack when done
context.pop()
# --8<-- [end:manual]
