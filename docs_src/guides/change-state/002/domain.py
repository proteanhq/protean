# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import Float, HasMany, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(required=True, max_length=100)
    body: Text()
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(required=True, max_length=50)
    rating: Float(max_value=5)


domain.init()
with domain.domain_context():
    post = Post(
        id="1",
        title="A Great Post",
        body="This is the body of a great post",
        comments=[
            Comment(id="1", content="Amazing!", rating=5.0),
            Comment(id="2", content="Great!", rating=4.5),
        ],
    )

    # This persists one `Post` record and two `Comment` records
    domain.repository_for(Post).add(post)
# --8<-- [end:full]
