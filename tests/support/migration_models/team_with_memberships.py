from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Clubs")


class Team(Aggregate):
    name: str = field(max_length=50)


class Membership(Aggregate, indexes=[Index("team_id", "user_id", unique=True)]):
    team_id: str = field(max_length=36)
    user_id: str = field(max_length=36)
