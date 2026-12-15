"""A domain module that defines its elements in the same file."""

from datetime import datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import DateTime, HasMany, Reference, String

domain = Domain(name="TEST9")


class Post(Aggregate):
    title: String(max_length=50)
    created_on: DateTime(default=datetime.now)

    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(max_length=500)
    post = Reference(Post)
