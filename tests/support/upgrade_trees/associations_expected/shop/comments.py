from protean import Entity
from protean.fields import field
from shop.books import Book


class Comment(Entity, part_of=Book):
    text: str | None = field(max_length=200, default=None)


class Review(Entity, part_of=Book):
    verdict: str | None = field(max_length=20, default=None)
