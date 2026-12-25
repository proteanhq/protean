from protean.fields import Reference, String
from shop.books import Book
from shop.domain import shop


@shop.entity(part_of=Book)
class Comment:
    text = String(max_length=200)
    book = Reference(Book)


@shop.entity(part_of=Book)
class Review:
    verdict = String(max_length=20)

    book = Reference(Book, referenced_as="isbn")
