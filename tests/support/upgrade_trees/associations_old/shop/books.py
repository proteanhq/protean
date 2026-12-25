from typing import TYPE_CHECKING

from protean.fields import HasMany, String
from shop.domain import shop

if TYPE_CHECKING:
    from shop.comments import Comment, Review


@shop.aggregate
class Book:
    isbn = String(identifier=True, max_length=13)
    title = String(max_length=100)
    comments: list["Comment"] = HasMany("Comment")
    reviews: list["Review"] = HasMany("Review", via="isbn")
