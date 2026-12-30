from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain(name="ChoosingElementsBlog")


# --8<-- [start:post]
class Post(Aggregate):
    title: str = field(max_length=200)
    content: str | None = None
    author_id: str
    published_at: datetime | None = None
    status: str = field(choices=["draft", "published"], default="draft")


# --8<-- [end:post]


# --8<-- [start:comment]
class Comment(Entity, part_of=Post):
    content: str = field(max_length=500)
    author_id: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# --8<-- [end:comment]


# --8<-- [start:email]
from protean import invariant
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=255)

    @invariant.post
    def must_contain_an_at_sign(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email format"]})


# --8<-- [end:email]

domain.init()
