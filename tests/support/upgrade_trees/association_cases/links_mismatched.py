from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()


@d.aggregate
class Book:
    isbn = String(identifier=True, max_length=13)
    comments = HasMany("Comment")


@d.entity(part_of=Book)
class Comment:
    book = Reference(Book, referenced_as="isbn")


@d.aggregate
class Order:
    items = HasMany("OrderItem", via="owner_id")


@d.entity(part_of=Order)
class OrderItem:
    owner = Reference(Order)
