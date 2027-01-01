from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Publishing")


# --8<-- [start:aggregate]
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)


# --8<-- [end:aggregate]

# --8<-- [start:helpers]
domain.init()

with domain.domain_context():
    post = Post(title="New Post")

    # Add comments
    post.comments.append(Comment(content="First comment", author="alice"))
    post.comments.extend(
        [
            Comment(content="Second comment", author="bob"),
            Comment(content="Third comment", author="alice"),
        ]
    )

    # Query within the collection
    alice_comments = [comment for comment in post.comments if comment.author == "alice"]
    bob_comment = next(comment for comment in post.comments if comment.author == "bob")

    # Remove
    post.comments.remove(bob_comment)
# --8<-- [end:helpers]

# --8<-- [start:navigation]
with domain.domain_context():
    # From parent to child
    post = Post(title="My Post")
    post.comments.append(Comment(content="Great post!", author="alice"))
    comments = post.comments  # List of Comment objects

    # From child to parent
    comment = post.comments[0]
    # The Post object
    post = comment.post  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Post's ID value
    post_id = comment.post_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
# --8<-- [end:navigation]
