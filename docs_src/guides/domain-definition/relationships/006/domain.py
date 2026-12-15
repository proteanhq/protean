from protean import Aggregate, Domain, Entity
from protean.fields import HasOne, Integer, String

domain = Domain(name="Publishing")


# --8<-- [start:dict]
class Post(Aggregate):
    title: String(max_length=100)
    stats = HasOne("Statistic")


class Statistic(Entity, part_of=Post):
    likes: Integer()
    dislikes: Integer()


domain.init()

with domain.domain_context():
    post = Post(title="My Post")
    post.stats = {"likes": 10, "dislikes": 1}
    # Equivalent to: post.stats = Statistic(likes=10, dislikes=1)
# --8<-- [end:dict]
