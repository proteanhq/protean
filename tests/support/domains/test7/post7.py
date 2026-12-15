from datetime import datetime

from protean import Aggregate, Entity
from protean.fields import DateTime, HasMany, Reference, String


class Post(Aggregate):
    title: String(max_length=50)
    created_on: DateTime(default=datetime.now)

    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(max_length=500)
    post = Reference(Post)
