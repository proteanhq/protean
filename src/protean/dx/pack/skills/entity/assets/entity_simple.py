"""Define a Comment entity inside a Post aggregate.

Usage:
    post = Post(title="My Post")
    comment = Comment(content="Great post!", author="John")
    post.add_comments([comment])
    domain.repository_for(Post).add(post)
"""

from protean import Domain
from protean.fields import HasMany, Integer, String, Text

domain = Domain()


@domain.aggregate
class Post:
    """An article published on a blog."""

    title: String(required=True, max_length=200)
    content: Text()
    status: String(max_length=20, default="draft")

    comments = HasMany("Comment")

    @property
    def comment_count(self) -> int:
        return len(self.comments) if self.comments else 0

    def publish(self):
        self.status = "published"


@domain.entity(part_of="Post")
class Comment:
    """A reader's comment on a post."""

    content: String(required=True, max_length=500, min_length=1)
    author: String(required=True, max_length=100, min_length=1)
    upvotes: Integer(default=0, min_value=0)

    def upvote(self):
        self.upvotes += 1

    @property
    def is_popular(self) -> bool:
        return self.upvotes >= 10


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        post = Post(
            title="Introduction to Domain-Driven Design",
            content="DDD is a software development approach...",
        )

        comment1 = Comment(
            content="Great introduction! Very helpful.",
            author="Alice",
        )
        comment2 = Comment(
            content="Looking forward to the next part.",
            author="Bob",
            upvotes=15,
        )

        post.add_comments([comment1, comment2])

        print(f"Post: {post.title}")
        print(f"Comments: {post.comment_count}")

        for comment in post.comments:
            print(f"  - {comment.author}: {comment.content}")
            print(f"    Upvotes: {comment.upvotes}, Popular: {comment.is_popular}")

        print(f"\nFirst comment's post: {comment1.post.title}")
        print(f"First comment's post ID: {comment1.post_id}")

        comment1.upvote()
        print(f"\nAfter upvote: {comment1.upvotes} upvotes")

        post.publish()
        print(f"Post status: {post.status}")
