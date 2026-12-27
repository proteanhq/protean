from typing import TYPE_CHECKING

from protean import Aggregate
from protean.fields import field

if TYPE_CHECKING:
    from shop.comments import Comment, Review


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)
    title: str | None = field(max_length=100, default=None)
    comments: list["Comment"] = field(via="book_isbn", default_factory=list)
    reviews: list["Review"] = field(via="isbn", default_factory=list)
