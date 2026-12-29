from protean import Aggregate, Domain, Entity
from protean.fields import HasOne, field

domain = Domain(name="Publishing")


# --8<-- [start:dict]
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    stats = HasOne("Statistic")


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None


domain.init()

with domain.domain_context():
    post = Post(title="My Post")
    post.stats = Statistic.from_dict({"likes": 10, "dislikes": 1})
# --8<-- [end:dict]
