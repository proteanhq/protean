"""Define a blog post aggregate with simple fields.

Usage:
    from protean import Domain
    domain = Domain()

    post = Post(title="My First Post", status="draft")
    domain.repository_for(Post).add(post)
"""

from datetime import date

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    """A blog post."""

    title: str = field(max_length=200)
    content: str | None = field(max_length=5000, default=None)
    status: str = field(max_length=20, default="draft")
    published_on: date | None = None
    view_count: int = 0


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        post = Post(
            title="Getting Started with Protean",
            content="Protean is a DDD framework...",
            status="draft",
            published_on=date.today(),
        )

        print(f"Created post: {post.title}")
        print(f"Status: {post.status}")
        print(f"ID: {post.id}")
        print(f"View count: {post.view_count}")
