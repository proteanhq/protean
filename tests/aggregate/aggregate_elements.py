from datetime import datetime

from protean import Aggregate, Entity
from protean.fields import DateTime, HasMany, HasOne, Integer, Reference, String, Text


class Post(Aggregate):
    title: String(required=True, max_length=1000)
    slug: String(required=True, max_length=1024)
    content: Text(required=True)
    posted_at: DateTime(default=datetime.now)

    meta = HasOne("tests.aggregate.aggregate_elements.PostMeta")
    comments = HasMany("tests.aggregate.aggregate_elements.Comment")


class PostMeta(Entity, part_of=Post):
    likes: Integer(default=0)

    post = Reference(Post)


class Comment(Entity, part_of=Post):
    content: Text(required=True)
    commented_at: DateTime(default=datetime.now)

    post = Reference(Post)
