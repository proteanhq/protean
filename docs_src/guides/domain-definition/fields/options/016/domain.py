# --8<-- [start:full]
from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Clubs")


class Membership(Aggregate, indexes=[Index("team_id", "user_id", unique=True)]):
    team_id: str = field(max_length=36)
    user_id: str = field(max_length=36)


# --8<-- [end:full]

domain.register(Membership)
domain.init(traverse=False)
